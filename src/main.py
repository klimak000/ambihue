import logging
import sys
import time
from json import JSONDecodeError
from pathlib import Path
from time import sleep
from typing import Any, Dict, Optional, Tuple, Union

from src.ambilight_tv import AmbilightTV
from src.color_mixer import ColorMixer
from src.config_loader import ConfigLoader
from src.hue_entertainment import HueEntertainmentGroupKit, detect_hue_entertainment

logger = logging.getLogger(__name__)


class AmbiHueMain:
    """Main class to run the AmbiHue application."""

    # Consecutive failed TV polls before the TV is considered offline
    _OFFLINE_AFTER_ERRORS = 5

    # Pause before retrying after the Hue bridge refuses a streaming session
    _HUE_RETRY_DELAY_S = 10.0

    def __init__(self, config_path: Union[str, Path] = "userconfig.yaml") -> None:
        """Initialize the AmbiHue main class."""
        self._config_loader = ConfigLoader(config_path)

        self._tv = AmbilightTV(self._config_loader.get_ambilight_tv())
        self._mixer = ColorMixer()

        self._light_setup = self._config_loader.get_lights_setup()

        self._tv_error_cnt = 0
        self._tv_is_online = True  # Track TV state
        self._tv_has_content = True  # Track if TV is showing actual content (not all black)

        # Get runtime error threshold from config
        tv_config = self._config_loader.get_ambilight_tv()
        self._runtime_error_threshold = tv_config.get("runtime_error_threshold", 10)

        # Get refresh rate from config (in milliseconds)
        # A value below the minimum would create a tight busy-loop hammering the
        # TV's HTTP API and consuming a full CPU core, so enforce a sane minimum.
        min_refresh_rate_ms = 10
        self._refresh_rate_ms = tv_config.get("refresh_rate_ms", min_refresh_rate_ms)
        if self._refresh_rate_ms == 0:
            # 0 is the documented "as fast as possible" setting
            logger.info(f"refresh_rate_ms=0: using minimum of {min_refresh_rate_ms}ms")
            self._refresh_rate_ms = min_refresh_rate_ms
        elif self._refresh_rate_ms < min_refresh_rate_ms:
            logger.warning(
                f"refresh_rate_ms={self._refresh_rate_ms} is too low, "
                f"clamping to {min_refresh_rate_ms}ms to avoid a busy loop"
            )
            self._refresh_rate_ms = min_refresh_rate_ms
        self._refresh_rate_s = self._refresh_rate_ms / 1000.0

        # Get idle refresh rate from config (when TV is black/off)
        self._idle_refresh_rate_ms = tv_config.get("idle_refresh_rate_ms", 1000)
        self._idle_refresh_rate_s = self._idle_refresh_rate_ms / 1000.0

        # Hue will be initialized after TV is ready
        self._hue: Optional[HueEntertainmentGroupKit] = None

        # Black screen timeout: tear down session after this many seconds of black
        self._black_screen_timeout_s = tv_config.get("black_screen_timeout_s", 30)
        self._black_since: Optional[float] = None  # timestamp when screen went black

        # Color transition smoothing (exponential moving average)
        # 0.0 = no smoothing (instant), 1.0 = maximum smoothing (very slow)
        self._smoothing_factor = max(0.0, min(tv_config.get("transition_smoothing", 0.5), 0.95))
        self._smoothing_factor_inv = 1.0 - self._smoothing_factor  # pre-compute
        self._previous_colors: Dict[str, Tuple[float, float, float]] = (
            {}
        )  # light_name -> (r, g, b) floats
        self._last_sent: Dict[str, Tuple[int, int, int]] = (
            {}
        )  # light_name -> (r, g, b) ints actually sent

        # Cache debug state to avoid per-frame log level checks
        self._is_debug = logger.getEffectiveLevel() <= logging.DEBUG

        # Status reporting
        self._frame_count = 0
        self._last_status_time = time.time()
        self._status_interval_s = 60  # Report status every 60 seconds

    def _read_tv(self) -> Optional[Dict[str, Any]]:
        """Read the Ambilight TV data.

        If the TV is not reachable, return None.

        Returns:
            Optional[Dict[str, Any]]: The JSON data from the TV or None if an error occurs.
        """
        try:
            tv_data = self._tv.get_ambilight_json()

            # TV came back online
            if not self._tv_is_online:
                logger.info("TV connection restored!")
                self._tv_is_online = True

            self._tv_error_cnt = 0  # reset error count on success
            return tv_data

        except (JSONDecodeError, RuntimeError) as err:
            self._tv_error_cnt += 1

            # A single failed poll is usually just the TV answering slower than
            # the read timeout - only report offline after consecutive errors.
            if self._tv_is_online:
                if self._tv_error_cnt >= self._OFFLINE_AFTER_ERRORS:
                    logger.warning(f"TV connection lost: {err}")
                    self._tv_is_online = False
                else:
                    logger.debug(f"TV read failed (attempt {self._tv_error_cnt}): {err}")
            elif self._tv_error_cnt % 100 == 0:
                # Log every ~1 second during extended offline period
                logger.debug(f"TV still offline (error count: {self._tv_error_cnt})")

            # Exit if threshold is set and reached
            if (
                self._runtime_error_threshold > 0
                and self._tv_error_cnt > self._runtime_error_threshold
            ):
                self._exit(10)

            return None  # return None if an error occurs

    def _log_status(self) -> None:
        """Log periodic status update every status_interval_s seconds."""
        current_time = time.time()
        elapsed = current_time - self._last_status_time

        if elapsed < self._status_interval_s:
            return  # not time yet

        if self._tv_has_content and self._frame_count > 0:
            # Streaming mode - report achieved Hz
            hz = self._frame_count / elapsed
            logger.warning(
                f"Status: Streaming at {hz:.1f} Hz ({self._frame_count} frames in {elapsed:.0f}s)"
            )
        elif self._hue is not None:
            # Session active but screen is black
            logger.warning("Status: Session active - TV screen is black")
        else:
            # Waiting for first TV data
            logger.warning("Status: Idle mode - waiting for TV content")

        # Reset counters
        self._frame_count = 0
        self._last_status_time = current_time

    def run(self) -> None:
        """Run the main loop of the AmbiHue application."""
        self._tv.wait_for_startup()
        logger.info("TV is ready, waiting for content before starting Hue Entertainment...")

        # Don't initialize Hue connection until TV has actual content
        self._hue = None
        logger.info("Starting AmbiHue application in polling mode...")

        next_frame_time = time.monotonic()

        while True:  # while true
            # Use idle refresh rate when no session or screen is black, normal rate when streaming
            if self._hue is None or not self._tv_has_content:
                current_refresh_rate = self._idle_refresh_rate_s
            else:
                current_refresh_rate = self._refresh_rate_s

            if current_refresh_rate > 0:
                # Deadline-based pacing: sleep only as long as needed to keep a
                # steady cadence, regardless of how long the frame below takes.
                now = time.monotonic()
                sleep_time = next_frame_time - now
                if sleep_time > 0:
                    sleep(sleep_time)
                    now = next_frame_time
                next_frame_time = now + current_refresh_rate
            else:
                next_frame_time = time.monotonic()

            # Periodic status logging (check every 100 frames to avoid per-frame time.time())
            if self._frame_count % 100 == 0:
                self._log_status()

            tv_data = self._read_tv()
            if tv_data is None:
                continue  # skip this loop if TV data is not available this time

            self._mixer.apply_tv_data(tv_data)

            if self._is_debug:
                self._mixer.print_colors()

            # Check if TV screen is all black (no content playing)
            is_black = self._mixer.is_all_black()

            if is_black:
                if self._tv_has_content:
                    logger.info("TV screen is black, pausing light updates")
                    self._tv_has_content = False
                    self._black_since = time.time()

                # Check if we should tear down an active session
                if self._hue is not None and self._black_since is not None:
                    black_duration = time.time() - self._black_since

                    # Check TV power state after 5s of black to detect standby
                    if black_duration >= 5:
                        powerstate = self._tv.get_powerstate()
                        if powerstate and powerstate != "On":
                            logger.warning(
                                f"TV power state: {powerstate}, stopping Entertainment session"
                            )
                            self._hue.close()
                            self._hue = None
                            self._black_since = None
                            self._previous_colors.clear()
                            self._last_sent.clear()
                            continue

                    # Fallback: tear down after timeout even if powerstate check fails
                    if black_duration >= self._black_screen_timeout_s:
                        logger.warning(
                            f"Black screen for {int(black_duration)}s, "
                            "stopping Entertainment session"
                        )
                        self._hue.close()
                        self._hue = None
                        self._black_since = None
                        self._previous_colors.clear()
                        self._last_sent.clear()

                continue  # skip - don't start session or send colors for black screen

            # Screen has content - reset black tracking
            if not self._tv_has_content:
                logger.info("TV content resumed")
            self._tv_has_content = True
            self._black_since = None

            # Start Entertainment session when we have actual content
            if self._hue is None:
                num_zones = self._mixer.num_colors
                logger.warning(
                    f"TV content detected ({num_zones} ambilight zones), "
                    "starting Entertainment session..."
                )

                # Check if any light has out-of-range positions and reassign if needed
                has_out_of_range = False
                for light_data in self._light_setup.values():
                    positions = light_data.get("positions") or []
                    if any(p >= num_zones for p in positions):
                        has_out_of_range = True
                        break

                if has_out_of_range:
                    logger.warning(f"Reassigning light positions for {num_zones}-zone TV...")
                    lights = list(self._light_setup.keys())
                    chunk_size = num_zones / len(lights)
                    for i, light_name in enumerate(lights):
                        start = int(round(i * chunk_size))
                        end = int(round((i + 1) * chunk_size))
                        new_positions = list(range(start, end))
                        self._light_setup[light_name]["positions"] = new_positions
                        logger.warning(f"  {light_name}: positions {new_positions}")
                else:
                    for light_name, light_data in self._light_setup.items():
                        logger.warning(
                            f"  {light_name}: positions {light_data.get('positions', [])}"
                        )

                try:
                    self._hue = HueEntertainmentGroupKit(
                        self._config_loader.get_hue_entertainment()
                    )
                except Exception as err:  # pylint: disable=broad-exception-caught
                    logger.error(
                        f"Could not start Entertainment session: {err} "
                        f"- retrying in {self._HUE_RETRY_DELAY_S:.0f}s"
                    )
                    self._hue = None
                    next_frame_time = time.monotonic() + self._HUE_RETRY_DELAY_S
                    continue
                logger.warning("Entertainment session started")

            for light_name, light_data in self._light_setup.items():
                color = self._mixer.get_average_color(light_data.get("positions") or [])
                new_rgb = (float(color.red), float(color.green), float(color.blue))

                # Apply exponential smoothing
                if self._smoothing_factor > 0 and light_name in self._previous_colors:
                    prev = self._previous_colors[light_name]
                    f = self._smoothing_factor
                    fi = self._smoothing_factor_inv
                    smoothed = (
                        prev[0] * f + new_rgb[0] * fi,
                        prev[1] * f + new_rgb[1] * fi,
                        prev[2] * f + new_rgb[2] * fi,
                    )
                else:
                    smoothed = new_rgb

                self._previous_colors[light_name] = smoothed
                out = (round(smoothed[0]), round(smoothed[1]), round(smoothed[2]))

                # Skip if color hasn't changed since last send
                if out != self._last_sent.get(light_name):
                    self._hue.set_color(light_data["id"], out)
                    self._last_sent[light_name] = out

                if self._is_debug:
                    logger.debug(f"Light: {light_name} - rgb{out} - {light_data} ")

            self._frame_count += 1

    def _exit(self, exit_code: int = 0) -> None:
        """Exit the AmbiHue application."""
        logger.warning(f"Exiting AmbiHue application {exit_code}.")
        if self._hue is not None:
            self._hue.close()
        self._tv.close()
        sys.exit(exit_code)


def verify_tv() -> None:
    """Verify the Ambilight TV connection."""
    config = ConfigLoader().get_ambilight_tv()
    data = AmbilightTV(config).get_ambilight_json()
    mixer = ColorMixer()
    mixer.apply_tv_data(data)
    mixer.print_colors()


def verify_hue() -> None:
    """Verify the Hue Entertainment connection."""
    config = ConfigLoader().get_hue_entertainment()
    hue = HueEntertainmentGroupKit(config)
    try:
        hue.set_color(0, (255, 0, 0))  # check zero index light
        logger.warning(
            "Hue light set to red for verification. Waiting 10 seconds before turning off."
        )
        sleep(10)
    finally:
        hue.close()


def discover_hue() -> None:
    """Discover Hue Entertainment configuration."""
    detect_hue_entertainment()
