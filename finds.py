"""Whether a try found something: noted in the facts (tries.found)."""


def found_something(archive, finds, kept):
    """Whether a try found something (Josh, Dec 14: only tries that didn't should count against a save): finds, or
    one of the saves it kept (indices) holds more than the save it beat. A shorter path to the same holdings isn't."""
    return finds > 0 or any(archive.holds_more(i) for i in kept)

