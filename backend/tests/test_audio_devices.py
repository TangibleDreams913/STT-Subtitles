import pytest

from stt_worker.audio import (
    DeviceUnavailableError,
    LoopbackDevice,
    list_loopback_devices,
    select_loopback_device,
)


def _available_devices() -> list[LoopbackDevice]:
    devices = list_loopback_devices()
    if not devices:
        pytest.skip("no WASAPI loopback devices on this machine")
    return devices


def test_loopback_enumeration_contract() -> None:
    devices = _available_devices()
    assert all(isinstance(d.index, int) for d in devices)
    assert all(d.name and "麦克风" not in d.name for d in devices)
    assert all(d.sample_rate > 0 and d.channels > 0 for d in devices)
    assert sum(1 for d in devices if d.is_default) <= 1
    as_dict = devices[0].to_dict()
    assert set(as_dict) == {"index", "name", "isDefault", "sampleRate", "channels"}


def test_select_default_and_explicit_device() -> None:
    devices = _available_devices()
    default = next((d for d in devices if d.is_default), None)
    if default is not None:
        assert select_loopback_device().index == default.index
    chosen = devices[0]
    assert select_loopback_device(index=chosen.index).index == chosen.index
    assert select_loopback_device(index=chosen.index, name=chosen.name).index == chosen.index


def test_select_mismatch_and_missing_device() -> None:
    devices = _available_devices()
    chosen = devices[0]
    with pytest.raises(DeviceUnavailableError):
        select_loopback_device(index=chosen.index, name="definitely not the same device")
    with pytest.raises(DeviceUnavailableError):
        select_loopback_device(index=987654)
    with pytest.raises(DeviceUnavailableError):
        select_loopback_device(name="no such loopback device")

    unique_names = [d for d in devices if sum(1 for other in devices if other.name == d.name) == 1]
    if unique_names:
        assert select_loopback_device(name=unique_names[0].name).index == unique_names[0].index
