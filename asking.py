"""
Asking as one of the run's moves (--goals): what would let somebody out of the rooms beside unknown ground (edges.py), asked of the live archive in memory, in other processes. Rows come back, never a state,
so nothing lent can get into the run; and all an asking begins with is in the rows of those before it and in the archive, so a chunk that was killed and is played again asks the same.
"""
import functools
import math

import edges
import facts

SENT_AT_ONCE = 10  # tries: a room's saves go along each time
TRIED = 2  # frames the tries play for each asked in throwaway copies, whatever is asked, before the next asking. The last one isn't paid yet: up to its size more than a third of a run goes into asking


def account(connection, run):
    """The frames asking has to its credit, dreams' (weak.py) and questions' alike; below nothing: the tries have yet to pay for it. It opens with the first asking: what a run
    played before it knew how to ask would have paid for hundreds of millions of frames at once."""
    asked, tried = facts.asked_and_tried(connection, run)
    return tried / TRIED - asked


def price(archive, questions):
    """The frames of the next asking, a round at first, twice as much each time nothing comes of it, less the more rooms it led to that
    were new, but never below the one batch that is played at least. Another way into the same one doesn't count."""
    rooms = len(edges.to_ask(archive, archive.steps.stood_in))
    asked = sum(question.frames + question.frames_without for question in questions)
    batch = edges.BATCH * edges.a_try()
    return max(batch, (rooms * batch + asked) / (1 + len({question.goal for question in questions if question.opened}))) if rooms else math.inf


def take_turn(archive, settings, questions, left, map_, say):
    """Asks if the one before is paid (left: the account). Gives its rows: facts.Question's columns but for when."""
    most = price(archive, questions)
    if left < 0 or most == math.inf:
        return []
    say(f"asking for {most / 1e6:.1f}M frames what would let her out of the rooms beside unknown ground")
    earlier = {question.start: edges.still_true(question, questions, archive.steps.is_the_rooms) for question in questions if question.left}  # the last of each room
    return edges.ask(archive, settings, archive.steps.stood_in, len(questions), most, functools.partial(map_, chunksize=SENT_AT_ONCE), say, earlier)
