"""Hue Light Bridge by Entertainment.

https://github.com/hrdasdominik/hue-entertainment-pykit/blob/main/src/hue_entertainment_pykit.py
"""

import logging
import time
from typing import Any, Dict, Tuple

import requests
from hue_entertainment_pykit import Streaming  # type: ignore  # missing some types
from hue_entertainment_pykit import Discovery, Entertainment, create_bridge, setup_logs

logger = logging.getLogger(__name__)


class HueEntertainmentGroupKit:

    def __init__(self, config: Dict[str, Any]) -> None:
        """Initialize the Hue Entertainment Group Kit.

        Args:
            config (Dict[str, Any]): Configuration dictionary containing the necessary parameters.

        Based on official documentation:
        https://github.com/hrdasdominik/hue-entertainment-pykit?tab=readme-ov-file#streaming
        """
        assert isinstance(config, dict), "Configuration must be a dictionary."

        # Initialize default logging
        setup_logs()

        # DEBUG and higher levels are active. ah_logger manages the root logging level.
        setup_logs(level=logging.DEBUG)

        # Set up the Bridge instance with the all needed configuration
        self._bridge = create_bridge(
            identification=config["_identification"],
            rid=config["_rid"],
            ip_address=config["_ip_address"],
            swversion=config["_swversion"],
            username=config["_username"],
            hue_app_id=config["_hue_app_id"],
            clientkey=config["_client_key"],
            name=config["_name"],
        )

        # Set up the Entertainment API service
        entertainment_service = Entertainment(self._bridge)

        # Fetch all Entertainment Configurations on the Hue bridge
        entertainment_configs = entertainment_service.get_entertainment_configs()

        # Add choose Entertainment Area selection logic
        entertainment_config = list(entertainment_configs.values())[config["index"]]

        # Keep track of the actual lights in the entertainment area so we can turn them off
        # cleanly when the application ends.
        self._light_ids = self._extract_light_ids(entertainment_config, config)

        # Set up the Streaming service
        self._streaming = Streaming(
            self._bridge, entertainment_config, entertainment_service.get_ent_conf_repo()
        )

        # Start streaming messages to the bridge
        self._streaming.start_stream()

        # Set the color space to xyb or rgb
        self._streaming.set_color_space("rgb")

    def set_color(
        self,
        light_id: int,
        color: Tuple[int, int, int],
    ) -> None:
        """Set given light to given color.

        Args:
            light_id (int): light ID inside the Entertainment API
            color (Tuple[int, int, int]): tuple for the color RGB8(int)
        """
        if self._streaming is None:
            raise RuntimeError("Hue entertainment stream is not active.")
        self._streaming.set_input((*color, light_id))

    def _extract_light_ids(self, entertainment_config: Any, config: Dict[str, Any]) -> list[int]:
        """Return Streaming channel IDs and print their Hue light names."""
        light_ids: list[int] = []

        services = getattr(entertainment_config, "light_services", [])
        for channel_id, service in enumerate(services):
            logger.debug("Processing light service: %s", service)

            rid = getattr(service, "rid", None)
            if rid is None:
                continue

            name = str(rid)
            try:
                response = requests.get(
                    f"https://{config['_ip_address']}/clip/v2/resource/light/{rid}",
                    headers={"hue-application-key": config["_username"]},
                    verify=False,
                    timeout=5,
                )
                response.raise_for_status()
                data = response.json().get("data", [])
                if data:
                    name = data[0].get("metadata", {}).get("name", rid)
            except requests.RequestException as exc:
                logger.warning("Could not fetch name for Hue light %s: %s", rid, exc)

            light_ids.append(channel_id)
            print(f"Light channel {channel_id}: {name} ({rid})")

        if not light_ids:
            logger.warning("No light IDs found in entertainment config; blackout will be skipped.")

        return light_ids

    def _turn_off_lights(self) -> None:
        """Send black values to all lights before stopping the stream."""
        if self._streaming is None or not self._light_ids:
            return

        logger.warning("Turning off Hue lights before stream shutdown.")
        for light_id in self._light_ids:
            try:
                self._streaming.set_input((0, 0, 0, light_id))
            except (AttributeError, RuntimeError, OSError, ValueError):
                logger.warning("Could not set black color for light %s.", light_id)

        time.sleep(0.1)

    def close(self) -> None:
        """Stop the streaming session and clean up the Hue connection."""
        streaming = getattr(self, "_streaming", None)
        if streaming is None:
            return

        logger.warning("Stopping Hue Entertainment stream.")

        try:
            streaming_service = getattr(streaming, "_streaming_service", None)
            if streaming_service is not None and streaming_service.is_stream_active():
                self._turn_off_lights()
                time.sleep(0.1)
                streaming.stop_stream()
        except Exception:  # pylint: disable=broad-except
            logger.exception("Hue stream shutdown failed; continuing application shutdown.")
        finally:
            self._streaming = None
            self._light_ids = []

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # pylint: disable=broad-except
            logger.exception("Failed to clean up Hue Entertainment stream.")


def detect_hue_entertainment() -> None:
    """Detect Hue Entertainment configuration."""
    print("Get ready to click Hue Bridge button. Sleeping for 5 seconds...")
    time.sleep(5)  # wait for user to click the button

    print("Click Hue Bridge button now!")
    bridges = Discovery().discover_bridges()

    obj_list = list(bridges.values())
    assert (
        len(obj_list) > 0
    ), "No Hue bridges found. Check your network connection. Did you click the button?"

    obj = obj_list[0]
    print("\nCopy & paste configuration to userconfig.yaml:\n")
    print(
        f'  _identification: "{obj._identification}"\n'  # pylint: disable=protected-access
        f'  _rid: "{obj._rid}"\n'  # pylint: disable=protected-access
        f'  _ip_address: "{obj._ip_address}"\n'  # pylint: disable=protected-access
        f"  _swversion: {obj._swversion}\n"  # pylint: disable=protected-access
        f'  _username: "{obj._username}"\n'  # pylint: disable=protected-access
        f'  _hue_app_id: "{obj._hue_app_id}"\n'  # pylint: disable=protected-access
        f'  _client_key: "{obj._client_key}"\n'  # pylint: disable=protected-access
        f'  _name: "{obj._name}"\n'  # pylint: disable=protected-access
    )
