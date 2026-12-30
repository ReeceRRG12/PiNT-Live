"""Write two offline poll pairs for Compare, using only synthetic switch replies."""

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pint_live.models import Poll
from pint_live.saved_poll import save_poll
from scripts.av_example import sample as av_sample
from scripts.multicast_example import GROUP, sample as multicast_sample


def samples() -> dict[str, Poll]:
    polls = {
        "before": av_sample(),
        "after": av_sample(healthy=True),
        "members-before": multicast_sample(),
        "members-after": multicast_sample(),
    }
    # Hall still lists Gi1/0/8. Its other member is no longer in the snapshot.
    hall = next(s for s in polls["members-after"].switches if s.hostname == "Hall")
    hall.av.igmp["20"].groups = [f"{GROUP} (Gi1/0/8)"]

    start = datetime(2026, 12, 30, 9, tzinfo=timezone.utc)
    for index, poll in enumerate(polls.values()):
        if poll.unpolled or len(poll.switches) != 3:
            raise RuntimeError("Incomplete synthetic AV replay")
        for seconds, switch in enumerate(poll.switches):
            switch.polled_at = start + timedelta(minutes=index * 15, seconds=seconds)
    return polls


def write(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    for name, poll in samples().items():
        save_poll(poll, folder / f"{name}.json")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    write(parser.parse_args().directory)
