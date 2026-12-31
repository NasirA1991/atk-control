"""UI-facing device state."""

from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Button:
    name: str
    action: str
    raw: str = ""
    action_id: str = ""
    readable: bool = True


@dataclass
class MouseState:
    # Identity / link
    vendor_id: int = 0
    product_id: int = 0
    usb_name: str = ""
    cid: int | None = None
    mid: int | None = None
    model_name: str = ""
    brand: str = "ATK"
    sensor: str = ""
    firmware: str = ""
    dongle_firmware: str = ""
    identity_issue: str = ""
    fixed_reply_seen: bool = False
    usb_bcd: str = ""
    via_receiver: bool = False
    receiver_name: str = ""
    receiver_pid: int | None = None
    rf_id: str = ""
    receiver_online: bool | None = None
    wired: bool = False
    read_only: bool = False
    telemetry_only: bool = False
    # Legacy read-only flag retained for older JSON snapshots; `support` is
    # the authoritative level.  It is not true for SUPPORT_EXPERIMENTAL.
    experimental: bool = False
    # One of "unknown", "recognised", "experimental", "verified" — the same
    # value the model table carries, so the UI, CLI and README agree.
    support: str = ""
    protocol: str = "v1"

    # Resolved by capabilities.resolve after a read. Empty on legacy snapshots.
    feature_access: dict[str, str] = field(default_factory=dict)
    feature_reasons: dict[str, str] = field(default_factory=dict)
    vendor_flags: dict[str, bool] = field(default_factory=dict)
    advertised: dict[str, bool] = field(default_factory=dict)
    polling_observed: bool = False
    stages_observed: bool = False
    fast_trigger: tuple[bool, bool] | None = None

    def can_write(self, feature: str) -> bool:
        return (not self.read_only and not self.telemetry_only
                and self.feature_access.get(feature) == "writable")

    def copy(self) -> "MouseState":
        """Return an isolated copy without generic deepcopy overhead."""
        return replace(
            self,
            feature_access=self.feature_access.copy(),
            feature_reasons=self.feature_reasons.copy(),
            vendor_flags=self.vendor_flags.copy(),
            advertised=self.advertised.copy(),
            stages=self.stages.copy(),
            stage_colors=self.stage_colors.copy(),
            buttons=self.buttons.copy(),
        )

    def __deepcopy__(self, memo: dict) -> "MouseState":
        cloned = self.copy()
        memo[id(self)] = cloned
        return cloned

    def without_feature_access(self) -> "MouseState":
        """Return a snapshot with observations and write permissions cleared."""
        return replace(
            self,
            feature_access={},
            feature_reasons={},
            ultra_long_range=None,
            ultra_long_range_checked=False,
            ultra_long_range_reply_length=None,
        )

    # Telemetry
    battery: int | None = None
    charging: bool | None = None
    voltage_mv: int | None = None

    # DPI
    dpi: int = 800
    dpi_y: int = 800
    stages: list[tuple[int, int]] = field(default_factory=list)
    active_stage: int = 0
    stage_count: int = 1
    stage_colors: list[str] = field(default_factory=list)
    # DPI writes need an identified sensor: its codec selects the encoding.
    dpi_writable: bool = True

    # Performance
    polling_rate: int = 1000
    lod_code: int | None = None
    lod_mm: float | None = None
    debounce_ms: int | None = None
    motion_sync: bool | None = None
    sleep_seconds: int | None = None
    ripple_control: bool | None = None
    straight_line: bool | None = None
    angle_enabled: bool | None = None
    angle_degrees: int | None = None
    performance_mode: bool | None = None
    sensor_mode: int | None = None
    # ATK HUB's FarDistance / Ultra Long Range Mode.  `checked` separates an
    # unprobed feature from a probe that failed or returned an unknown value.
    ultra_long_range: bool | None = None
    ultra_long_range_checked: bool = False
    ultra_long_range_reply_length: int | None = None

    # Read-only observations from the existing V1 system block.
    wheel_guard_ms: int | None = None
    dpi_toggle_enabled: bool | None = None

    # Lighting
    led_mode: int | None = None
    led_brightness: int | None = None
    led_speed: int | None = None

    # Stored configuration
    profile: int | None = None
    buttons: list[Button] = field(default_factory=list)

    # Support flags discovered while reading
    supports_angle: bool = False
    supports_performance_mode: bool = False
    supports_sensor_max: bool = False
    supports_button_remap: bool = False
    supports_lighting: bool = False
    supports_stage_colors: bool = False
    supports_stage_count: bool = True

    @property
    def connected_name(self) -> str:
        return self.model_name or self.usb_name or "ATK/VXE mouse"

    @property
    def identity(self) -> str:
        if self.cid is None or self.mid is None:
            return "—"
        return f"{self.cid}, {self.mid}"

    @property
    def link_label(self) -> str:
        if self.wired:
            return "USB cable"
        if self.via_receiver:
            return self.receiver_name or "Wireless receiver"
        return "2.4 GHz wireless"


def read_only_reason(state: MouseState) -> str | None:
    """Shared user-facing reason for a locked or telemetry-only device.

    The GTK notice, CLI status support line and CLI write rejection use this
    wording.
    """
    if not state.read_only and not state.telemetry_only:
        return None
    if state.identity_issue:
        return ("Could not identify the paired mouse. Wake it and refresh." if state.via_receiver
                else "Could not identify the mouse. Reconnect the cable and refresh.")
    if state.telemetry_only and state.support == "recognised":
        return "HUB identity recognised. Only read-only observations are available."
    if state.telemetry_only:
        return "Battery-only support; settings are not available yet."
    if state.support in ("recognised", "experimental") or state.experimental:
        return (
            "This model is recognized, but its settings are not verified yet; "
            "settings are read-only."
        )
    if state.support == "verified":
        return (
            "This verified model is read-only on the current connection; "
            "check the interface or reconnect."
        )
    return (
        "This model is not in the supported model database yet; settings are "
        "read-only."
    )
