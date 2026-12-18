"""STT Subtitles local Python sidecar.

The sidecar owns all compute-heavy work (media probing, speech-to-text and
translation) and talks to the Qt client over a newline-delimited JSON protocol
on stdin/stdout. Nothing in this package may write non-protocol bytes to stdout.
"""

__version__ = "0.1.0"
