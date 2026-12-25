"""Base class for font providers."""

from abc import ABC, abstractmethod
from typing import ClassVar


class FontProvider(ABC):
    """Base class for font providers."""

    # Override in subclasses
    NAME: ClassVar[str]
    PREFIX: ClassVar[str]
    DISPLAY_NAME: ClassVar[str]
    # Bump when cached files of an older pycons must be downloaded again
    # (changed source or mapping format).
    CACHE_REVISION: ClassVar[int] = 1

    # The version is only looked up before a download, which has a cache of its own: a wrong
    # answer in the HTTP cache would just keep a new attempt from working.
    def __init__(self, use_cache: bool = False) -> None:
        super().__init__()
        self.use_cache = use_cache

    @abstractmethod
    async def get_latest_version(self) -> str:
        """Get the latest version from the source."""
        ...

    @abstractmethod
    def get_download_urls(self, version: str) -> tuple[str, str]:
        """Get URLs for the font file and mapping.

        Returns:
            Tuple of (ttf_url, mapping_url)
        """
        ...

    @abstractmethod
    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        """Process the raw mapping data into a name->unicode dict.

        Different fonts provide their mappings in different formats (JSON, CSS, etc).
        This method handles the font-specific processing.

        Args:
            mapping_data: Raw bytes of the mapping file

        Returns:
            Dict mapping icon names to unicode points
        """
        ...
