"""Make several videos in a row. Each one has another topic, and every one waits for a person."""
from . import audience, db, locks

SPARE_TRIES = 2  # extra attempts for videos that did not work out


def run(count: int) -> int:
    """Returns how many videos are ready. The whole batch is for one audience."""
    with audience.keep():
        audience.require_research()
        return make(count)


def make(count: int) -> int:
    from . import graph
    if not 1 <= count <= 10:
        raise RuntimeError("Choose 1 to 10 videos.")
    db.step("start videos", "human", detail=f"{count} video{'s' * (count > 1)}")
    made, topics, problems = 0, [], []
    for n in range(1, count + SPARE_TRIES + 1):
        locks.note("make", what=f"making video {made + 1} of {count}", done=made, total=count, problems=problems)
        print(f"\nVideo {made + 1} of {count}" + (f" (attempt {n})" if n != made + 1 else ""), flush=True)
        try:
            r = graph.run(wait=True, avoid=topics)
            topics.append(r["plan"]["topic"])
            if r["outcome"] == "waiting for approval":
                made += 1
            else:
                problems.append(r["outcome"])
            print(f"  {r['outcome']}", flush=True)
        except Exception as e:  # one video that fails must not stop the others
            problems.append(locks.short(e))
            print(f"  this video failed: {locks.short(e)}", flush=True)
        if made == count or locks.stopping("make"):
            break
    locks.note("make", what="making videos", done=made, total=count, problems=problems)
    print(f"\n{made} of {count} videos are ready to watch.", flush=True)
    if not made:
        raise RuntimeError("No video was made. " + problems[-1])
    return made
