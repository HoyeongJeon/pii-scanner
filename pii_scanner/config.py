from dataclasses import dataclass, field


@dataclass
class ScanConfig:
    disabled: set[str] = field(default_factory=set)
    enabled: set[str] = field(default_factory=set)
    exclude_dirs: set[str] = field(default_factory=lambda: {".git", "__pycache__"})
    extensions: set[str] = field(default_factory=lambda: {
        ".txt", ".csv", ".hwpx", ".hwp", ".docx", ".xlsx", ".xls", ".pdf", ".png", ".jpg", ".jpeg",
    })
