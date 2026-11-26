"""Plans Overlay: overlay two PDF drawing revisions and report what changed.

The package reads as the pipeline it is:

- ``raster``   PDF -> pixels (pymupdf, lazy import)
- ``pixdiff``  tile-based pixel diff between two grayscale rasters
- ``classify`` git-diff classification of each changed region
               (removed / added / moved / changed)
- ``model``    the revdiff/1 result schema
- ``compare``  the library-level pipeline tying the above together
- ``sheets``   sheet-number reading from title blocks + set pairing
- ``viewer``   the sheet-diff viewer page builder
- ``upload``   multipart upload parsing (spool + mmap)
- ``runs``     per-comparison state and background scheduling
- ``server``   the local web server (routing only)
- ``static/``  the frontend: plain HTML/CSS/JS, no build step
"""

__version__ = "2.0.0"


class RevDiffError(Exception):
    """Any user-facing failure in the rev-diff pipeline."""
