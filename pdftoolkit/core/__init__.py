"""PDF engine: pure functions with no user interface code.

Every long-running function accepts ``progress(percent, message)``. The callback
may raise to cancel the job.
"""

PDF_EXT = {".pdf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"}
OFFICE_EXT = {".docx", ".doc", ".odt", ".rtf", ".txt", ".pptx", ".ppt", ".odp", ".xlsx", ".xls", ".ods"}


def report(progress, pct, msg=""):
    if progress:
        progress(int(max(0, min(100, pct))), msg)
