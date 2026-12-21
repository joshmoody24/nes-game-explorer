"""Whether a try found something: what counts against a save's tries (credited)."""


def found_something(archive, finds, kept):
    """Whether a try found something (Josh, Dec 14: only tries that didn't should count against a save): finds, or
    one of the saves it kept (indices) holds more than the save it beat. A shorter path to the same holdings isn't."""
    return finds > 0 or any(archive.holds_more(i) for i in kept)


def credited(archive, start, new_places, kept):
    """A try from save start ended, keeping saves kept (indices), new_places among their places: whether it found
    something, credited to the save holding start's tries."""
    found = found_something(archive, len(new_places), kept)
    archive.credit(start, found, len(new_places))
    return found
