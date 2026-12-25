"""Structured incident records, prevention rules and local recurrence search."""

from .frontmatter import FrontmatterError, parse_frontmatter
from .gate import check_pr
from .index import check_index, generate_index, write_index
from .repository import Issue, Postmortem, Repository, load_repository, stats
from .search import Match, search

__version__ = "0.1.0"
__all__ = [
    "FrontmatterError",
    "Issue",
    "Match",
    "Postmortem",
    "Repository",
    "check_index",
    "check_pr",
    "generate_index",
    "load_repository",
    "parse_frontmatter",
    "search",
    "stats",
    "write_index",
]
