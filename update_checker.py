import json
import re
from urllib.parse import quote
from urllib.request import Request, urlopen


GITHUB_REPOSITORY = "derycode50/hotel-pos"
GITHUB_RELEASES_API = (
    f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases?per_page=100"
)


def _parse_version(value):
    if not isinstance(value, str):
        raise ValueError(f"Unsupported release version: {value}")
    match = re.fullmatch(
        r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
        r"(?:-([0-9A-Za-z.-]+))?",
        value.strip(),
    )
    if not match:
        raise ValueError(f"Unsupported release version: {value}")
    major, minor, patch, prerelease = match.groups()
    identifiers = None
    if prerelease:
        parts = prerelease.split(".")
        if any(not part for part in parts):
            raise ValueError(f"Unsupported release version: {value}")
        if any(
            part.isdigit() and len(part) > 1 and part.startswith("0")
            for part in parts
        ):
            raise ValueError(f"Unsupported release version: {value}")
        identifiers = tuple(
            (0, int(part)) if part.isdigit() else (1, part)
            for part in parts
        )
    return (int(major), int(minor), int(patch)), identifiers


def is_newer_version(candidate, current):
    candidate_base, candidate_pre = _parse_version(candidate)
    current_base, current_pre = _parse_version(current)
    if candidate_base != current_base:
        return candidate_base > current_base
    if candidate_pre is None:
        return current_pre is not None
    if current_pre is None:
        return False
    for candidate_part, current_part in zip(candidate_pre, current_pre):
        if candidate_part == current_part:
            continue
        if candidate_part[0] != current_part[0]:
            return candidate_part[0] == 0
        return candidate_part[1] > current_part[1]
    return len(candidate_pre) > len(current_pre)


def find_newer_release(releases, current_version):
    newest = None
    for release in releases:
        if not isinstance(release, dict):
            continue
        if release.get("draft"):
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        try:
            is_newer = is_newer_version(tag, current_version)
        except ValueError:
            continue
        if is_newer and (
            newest is None or is_newer_version(tag, newest["tag_name"])
        ):
            newest = release
    return newest


def release_page_url(tag):
    _parse_version(tag)
    return (
        f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/"
        f"{quote(tag, safe='')}"
    )


def fetch_newer_release(current_version):
    request = Request(
        GITHUB_RELEASES_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "DerycodeHotel-Updater",
        },
    )
    with urlopen(request, timeout=10) as response:
        releases = json.loads(response.read().decode("utf-8"))
    if not isinstance(releases, list):
        raise ValueError("GitHub returned an unexpected releases response.")
    return find_newer_release(releases, current_version)
