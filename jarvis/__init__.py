from . import runtime

runtime.quiet_startup()  # before any library is imported, so its start-up warnings never print
