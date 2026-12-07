import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote

import frontmatter

from backend_models import (
    ConstitutionFolder,
    ConstitutionHierarchy,
    RemoteConstitutionMetadata,
)
from config import CONFIG
from utils import shout_if_fails

CONSTITUTIONS_DIR = Path(CONFIG.get("constitutions_dir", "data/constitutions")).resolve()
CONSTITUTIONS_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger(__name__)


def get_constitution_hierarchy(base_dir: Optional[Path] = None) -> ConstitutionHierarchy:
    """Scan CONSTITUTIONS_DIR recursively to build a deterministic folder/file tree."""
    target_dir = (base_dir or CONSTITUTIONS_DIR).resolve()
    root_folders_dict: Dict[str, ConstitutionFolder] = {}
    root_constitutions: List[RemoteConstitutionMetadata] = []
    folder_map: Dict[str, ConstitutionFolder] = {}

    for md_path in sorted(target_dir.rglob("*.md")):
        if md_path.is_symlink():
            continue
        try:
            resolved_md = md_path.resolve()
            if not resolved_md.is_relative_to(target_dir):
                continue
            relative_path_obj = md_path.relative_to(target_dir)
            relative_path_str = relative_path_obj.as_posix()
            filename = md_path.name

            post = frontmatter.load(resolved_md)
            title = post.metadata.get(
                "title", filename.removesuffix(".md").replace("_", " ").title()
            )
            description = post.metadata.get("description")

            metadata = RemoteConstitutionMetadata(
                title=str(title),
                description=str(description) if description is not None else None,
                relativePath=relative_path_str,
                filename=filename,
            )

            parent_rel_path = relative_path_obj.parent.as_posix()
            if parent_rel_path == ".":
                root_constitutions.append(metadata)
            else:
                current_parent_rel_path = ""
                parent_folder_obj = None
                for i, part in enumerate(relative_path_obj.parent.parts):
                    folder_rel_path = "/".join(relative_path_obj.parent.parts[: i + 1])
                    if folder_rel_path not in folder_map:
                        new_folder = ConstitutionFolder(
                            folderTitle=part.replace("_", " ").title(),
                            relativePath=folder_rel_path,
                        )
                        folder_map[folder_rel_path] = new_folder
                        if (
                            current_parent_rel_path
                            and current_parent_rel_path in folder_map
                        ):
                            folder_map[current_parent_rel_path].subFolders.append(
                                new_folder
                            )
                        elif i == 0:
                            root_folders_dict[part] = new_folder

                    parent_folder_obj = folder_map[folder_rel_path]
                    current_parent_rel_path = folder_rel_path

                if parent_folder_obj:
                    parent_folder_obj.constitutions.append(metadata)
                else:
                    logger.error(
                        "Could not create parent folder for '%s'", relative_path_str
                    )
        except Exception as exc:
            logger.error("Error processing constitution %s: %s", md_path.name, exc)

    def sort_folder_contents(folder: ConstitutionFolder) -> None:
        folder.subFolders.sort(key=lambda f: f.folderTitle)
        folder.constitutions.sort(key=lambda c: c.filename)
        for sub_folder in folder.subFolders:
            sort_folder_contents(sub_folder)

    root_constitutions.sort(key=lambda c: c.filename)
    sorted_root_folders = sorted(
        root_folders_dict.values(), key=lambda f: f.folderTitle
    )
    for folder in sorted_root_folders:
        sort_folder_contents(folder)

    return ConstitutionHierarchy(
        rootConstitutions=root_constitutions,
        rootFolders=sorted_root_folders,
    )


def get_available_constitutions(base_dir: Optional[Path] = None) -> Dict[str, str]:
    """Return a flat mapping of {relativePath: title} for all available constitutions."""
    hierarchy = get_constitution_hierarchy(base_dir=base_dir)
    available: Dict[str, str] = {}

    for item in hierarchy.rootConstitutions:
        available[item.relativePath] = item.title

    def visit(folders: List[ConstitutionFolder]) -> None:
        for folder in folders:
            for item in folder.constitutions:
                available[item.relativePath] = item.title
            visit(folder.subFolders)

    visit(hierarchy.rootFolders)
    return dict(sorted(available.items()))


def get_constitution_content(
    relativePath: str, base_dir: Optional[Path] = None
) -> Optional[str]:
    """Read constitution body after YAML frontmatter with strict path-traversal guards."""
    target_dir = (base_dir or CONSTITUTIONS_DIR).resolve()
    if not isinstance(relativePath, str):
        return None
    candidate = unquote(relativePath).strip().replace("\\", "/")
    if (
        not candidate
        or "\x00" in candidate
        or candidate.startswith("/")
        or os.path.isabs(candidate)
    ):
        logger.warning("Invalid relative path format requested: %r", relativePath)
        return None

    parts = [part for part in candidate.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        logger.warning("Disallowed path traversal segment in: %r", relativePath)
        return None

    normalized = "/".join(parts)
    if not normalized.lower().endswith(".md"):
        normalized_md = f"{normalized}.md"
    else:
        normalized_md = normalized

    raw_target = target_dir / normalized_md
    if raw_target.is_symlink():
        logger.warning("Rejected symlink constitution path: %r", relativePath)
        return None

    try:
        full_path = raw_target.resolve()
        if not full_path.is_relative_to(target_dir) or full_path == target_dir:
            logger.warning(
                "Security Alert: path traversal blocked for %r -> %s",
                relativePath,
                full_path,
            )
            return None
        if not full_path.is_file() or full_path.suffix.lower() != ".md":
            return None
        post = frontmatter.load(full_path)
        return post.content
    except Exception as exc:
        logger.error("Error reading constitution %r: %s", relativePath, exc)
        return None


@shout_if_fails
def get_combined_constitution_content(
    relativePaths: List[str], base_dir: Optional[Path] = None
) -> Tuple[str, List[str]]:
    """Combine content from multiple valid constitutions in deterministic order."""
    valid_paths_input = [
        p.strip()
        for p in relativePaths
        if isinstance(p, str) and p.strip() and p.strip() != "none"
    ]
    if not valid_paths_input:
        return "", []

    combined_parts: List[str] = []
    loaded_paths: List[str] = []
    for rel_path in sorted(set(valid_paths_input)):
        content = get_constitution_content(rel_path, base_dir=base_dir)
        if content is not None:
            combined_parts.append(content)
            loaded_paths.append(rel_path)
        else:
            logger.warning("Could not load content for constitution path: %s", rel_path)

    if not loaded_paths:
        return "", []
    return "\n\n---\n\n".join(combined_parts), loaded_paths
