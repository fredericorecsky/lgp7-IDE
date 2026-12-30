"""LGP7 IDE ("Ludicrous Good Phone 7" IDE), a local code viewer and editor: see GUIDELINES.md."""

# The one version of the editor, Semantic Versioning (https://semver.org): MAJOR.MINOR.PATCH.
# MAJOR: a breaking change (settings keys removed, API or UI contract changed). MINOR: new
# features, backwards compatible (0.8 -> 0.9.0). PATCH: fixes only. The Makefile reads this
# line for `python -m editor.dist`, the MCP endpoint reports it, releases are git tags `v<version>`.
__version__ = "0.20.0"
