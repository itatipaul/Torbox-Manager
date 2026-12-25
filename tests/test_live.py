import time
from types import SimpleNamespace as NS
from torbox_manager.live import live_items
from torbox_manager.models import StatusGroup
from torbox_manager.transfers import TransferManager


def _local(state, speed):
    return NS(id=state, name=state, state=state, speed=speed, eta=1, received=50, total_size=100, expected_size=0)


def test_only_active_downloads_are_listed_and_stalled_ones_stay():
    cloud = NS(kind=NS(value="torrent"), id=1, name="c", progress=.25, download_speed=0, upload_speed=0,
               status_group=StatusGroup.DOWNLOADING)
    items = live_items([cloud], [_local("downloading", 0), _local("paused", 0)])
    assert [(i.local, i.fraction) for i in items] == [(True, .5), (False, .25)]


def test_stale_speed_is_cleared():
    fresh, stale = _local("downloading", 10), _local("queued", 10)
    manager = NS(list=lambda: [fresh, stale], _speed_at={fresh.id: time.monotonic()})
    TransferManager.expire_stale_speeds(manager)
    assert (fresh.speed, stale.speed) == (10, 0)
