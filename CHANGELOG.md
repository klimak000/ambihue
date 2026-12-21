# Changelog

All notable changes to this project will be documented in this file.

## [2.0.6] - 2026-12-18

### Fixed
- Add-on crashed at startup when the Hue bridge refused the streaming
  (DTLS) handshake with a fatal alert. It now asks the bridge to reset the
  Entertainment area and retries up to 3 times, and if the bridge still
  refuses, logs a clear error and retries every 10 seconds instead of exiting

## [2.0.5] - 2026-12-05

### Fixed
- Add-on crashed when the Hue streaming session was already closed at
  teardown (black screen timeout, TV standby or bridge-side disconnect);
  a dead stream is now logged and ignored

## [2.0.4] - 2026-07-02

### Security
- Files containing credentials (options.json, ambihue_state.json,
  userconfig.yaml, TV pairing state) are now written with 0o600 permissions
- Credentials are redacted from debug logs and Supervisor API error logs
- SSDP discovery validates that LOCATION URLs match the responding device
  and point to private IPs (mitigates spoofed-response SSRF)
- Removed unused auth_api permission from the add-on manifest

### Changed
- Main loop uses deadline-based pacing (steadier update rate regardless of
  how long each TV/Hue round-trip takes)
- Hue Entertainment session teardown is now explicit instead of relying on
  garbage collection
- TV HTTP client uses a separate connection timeout (2s) from the read
  timeout (0.2s), so reconnecting after TV startup is more reliable
- Removed ineffective HTTP/2 flag and unused urllib3 dependency; moved
  mypy-only type stubs to dev requirements

## [2.0.3] - 2026-07-02

### Changed
- "TV connection lost" is now only logged after 5 consecutive failed polls;
  a single poll exceeding the read timeout no longer produces a warning
- `refresh_rate_ms: 0` (the documented "as fast as possible" default) no
  longer logs a clamping warning on every start

## [2.0.2] - 2026-07-02

### Added
- Before requiring PIN pairing, the add-on now probes for an ambilight
  endpoint that works without credentials (many TVs only enforce pairing on
  HTTPS port 1926 while HTTP port 1925 is open) and uses it when available,
  so no pairing is needed at all on those TVs

### Fixed
- Pairing was reported successful even when the TV rejected it: Philips TVs
  report a failed pair/grant (expired or wrong PIN) as HTTP 200 with an
  `error_id` in the body, so the add-on stored credentials the TV never
  accepted and got stuck on HTTP 401 without ever re-pairing
- Stored TV credentials are now verified at startup; if the TV rejects them,
  they are discarded and a new PIN pairing is started automatically

## [2.0.1] - 2026-07-02

### Fixed
- TV pairing was skipped on TVs that answer unauthenticated requests with an
  HTTP 200 HTML "Unauthorized" page instead of a 401: the no-auth probe now
  requires a JSON ambilight payload, so these TVs correctly enter the PIN
  pairing flow
- Clear "pairing required" error message when the TV rejects requests as
  unauthorized, instead of dumping the raw HTML page on every poll

## [1.3.1] - 2025-01-21

### Changed
- Disabled form-based configuration UI in favor of YAML-only editing
- Added panel icon (mdi:television-ambient-light) for better visual identification

### Fixed
- Resolved issues with complex configuration not rendering properly in form UI

## [1.3.0] - 2025-01-21

### Added
- **Automation Mode**: Add-on can now wait indefinitely for TV and never exit on connection loss
- New `runtime_error_threshold` configuration parameter (0 = never exit, >0 = exit after N errors)
- Support for `wait_for_startup_s: 0` to wait indefinitely for TV at startup
- TV state tracking with connection lost/restored logging
- Comprehensive Home Assistant automation documentation in DOCS.md
- Two operation modes: Polling Mode (default) and Automation Mode (for HA integration)

### Changed
- Improved logging: Log TV state transitions instead of every error
- Reduced log spam: Log waiting messages every 5 minutes instead of continuously
- Poll every 5 seconds when waiting for TV (reduced from continuous polling)
- Enhanced error handling with state-aware logging

### Fixed
- Removed corrupted + characters from source files (cleanup from bad merge)

## [1.2.0] - 2025-01-XX

### Added
- HTTPX library integration for faster HTTP/2 communication with TV
- Performance improvements: reduced API response time from 90ms to 55ms
- Enhanced logger with proper level getter functionality
- Debug time measurements for performance profiling

### Changed
- Replaced `requests` library with `httpx` for better performance
- Updated main loop sleep time to 10ms for better responsiveness
- Improved error handling and logging throughout the application

### Fixed
- Fixed lights_setup configuration issues
- Clarified setup steps in documentation

## [1.1.1] - 2025-01-XX

### Added
- ARM platform support (armv7, aarch64)
- Enhanced Home Assistant integration documentation

### Changed
- Optimized main loop sleep time from 10ms to 1ms for better performance
- Improved logger level getter implementation

### Fixed
- Various stability improvements for ARM architectures

## [1.1.0] - 2025-01-XX

### Added
- Home Assistant add-on integration
- Configuration loading from Home Assistant `/data/options.json`
- Multi-architecture Docker build support (amd64, aarch64, armv7)
- GitHub Actions workflows for CI/CD
- Super-Linter integration for code quality

### Changed
- Restructured configuration to support both standalone and HA modes
- Updated documentation with Home Assistant installation instructions

## [1.0.1] - 2025-01-XX

### Added
- DigestAuth support for Android TV authentication
- User/password authentication for newer Philips Android TVs

### Fixed
- Authentication issues with Android-based Philips TVs

## [1.0.0] - Initial Release

### Added
- Core functionality to sync Philips Ambilight with Hue lights
- Support for Hue Entertainment Area API (15 updates/second)
- Configurable light positioning with 17 TV zones
- Support for up to 4 lights (A, B, C, D)
- TV connection verification
- Hue Bridge connection verification
- Automatic Hue Entertainment Area discovery
- Color averaging from multiple TV zones
- RGB to CSS color name conversion
- Comprehensive logging with colored output
- Configuration via YAML files
- Multi-stage Docker build with linters
- Support for Philips TV API v1, v5, and v6
- Graceful error handling and TV connection monitoring
