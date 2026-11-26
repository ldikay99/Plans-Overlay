"""drawing-rev-diff: overlay two PDF drawing revisions and report what changed."""

__version__ = "0.1.0"


class RevDiffError(Exception):
    """Any user-facing failure in the rev-diff pipeline."""
