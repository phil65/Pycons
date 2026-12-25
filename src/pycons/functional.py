"""Functional API for looking up font icons."""

# Re-export the Icon class with absolute import
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    from pycons.font_providers.models import Icon


async def get_icon(icon_name: str) -> Icon:
    """Get a font icon, downloading the font on first use.

    Args:
        icon_name: Name in format "prefix.name" (e.g. "fa.heart")

    Returns:
        Icon with the Unicode character and the path to the font file

    Raises:
        ValueError: If the prefix is unknown or the icon does not exist
        RuntimeError: If the server sent something else than the font
    """
    from pycons.font_providers.registry import FontRegistry

    registry = FontRegistry()
    return await registry.get_icon(icon_name)


def get_icon_sync(icon_name: str) -> Icon:
    """Synchronous version of `get_icon`.

    Also works when called from code running inside an event loop: the lookup then
    runs in a separate thread, blocking the caller until it is done.
    """
    from anyenv import run_sync

    return run_sync(get_icon(icon_name))


async def get_icon_from_iconify_id(iconify_id: str) -> Icon:
    """Get an icon using an Iconify identifier format.

    Args:
        iconify_id: Icon identifier in Iconify format (e.g., "mdi:home" or
                   "material-symbols:home-outline")

    Returns:
        Icon object

    Raises:
        ValueError: If the icon identifier is invalid or the icon is not found
    """
    from pycons.font_providers.registry import FontRegistry

    # Parse the Iconify identifier
    if ":" not in iconify_id:
        msg = f"Invalid Iconify identifier: {iconify_id}. Expected format: 'prefix:name'"
        raise ValueError(msg)

    namespace, icon_name = iconify_id.split(":", 1)

    # Map Iconify namespaces to our provider prefixes
    namespace_map = {
        "mdi": "mdi",  # Community Material Design
        "fa6-regular": "fa",  # Font Awesome Regular
        "fa6-solid": "fas",  # Font Awesome Solid
        "fa6-brands": "fab",  # Font Awesome Brands
        "codicon": "msc",  # VS Code Codicons
        "ph": "ph",  # Phosphor
        "ri": "ri",  # Remix
        "el": "el",  # Elusive
    }

    # Iconify's material-symbols set names the style family by a suffix ("-rounded",
    # "-sharp", none for Outlined) and the unfilled variant by "-outline" in front of it
    # ("home-outline-rounded"). The fonts are separate per family and draw the unfilled
    # glyph by default, so both suffixes get removed.
    # In two names "-rounded" does not mean the family, but belongs to the name.
    special_names = {
        "error-circle-rounded": "mso.error-circle-rounded",
        "power-rounded": "msr.power-settings-new",
    }
    if namespace == "material-symbols" and icon_name in special_names:
        prefix, name = special_names[icon_name].split(".")
    elif namespace == "material-symbols":
        name, prefix = icon_name, "mso"
        for suffix, family_prefix in (("-rounded", "msr"), ("-sharp", "mss")):
            if name.endswith(suffix):
                name, prefix = name.removesuffix(suffix), family_prefix
                break
        name = name.removesuffix("-outline")
    else:
        # For other namespaces, look up the mapping
        prefix = namespace_map.get(namespace)
        if not prefix:
            msg = f"Unsupported Iconify namespace: {namespace}"
            raise ValueError(msg)
        name = icon_name

    # Use our standard get_icon method with the mapped prefix and name
    registry = FontRegistry()
    return await registry.get_icon(f"{prefix}.{name}")
