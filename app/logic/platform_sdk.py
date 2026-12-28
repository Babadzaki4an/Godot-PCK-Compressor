import re
from pathlib import Path

from app.resources import ResourceManager, PlatformSDKData


class PlatformSdkInjector:
    """Replace only SDK snippets previously inserted by this application."""

    START_MARKER = "<!-- auto-pck-sdk:start -->"
    END_MARKER = "<!-- auto-pck-sdk:end -->"

    @classmethod
    def _remove_owned_blocks(cls, html: str) -> str:
        html = re.sub(
            re.escape(cls.START_MARKER) + r".*?" + re.escape(cls.END_MARKER) + r"\s*",
            "",
            html,
            flags=re.DOTALL,
        )
        for name in ResourceManager.get_plarform_names():
            data: PlatformSDKData | None = ResourceManager.get_platform_sdk_data(name)
            if not data:
                continue
            legacy_marker = f"<!-- added by auto-pck {name} -->"
            legacy_block = legacy_marker + data.sdk_script + data.sdk_init
            html = html.replace(legacy_block, "")
        return html

    @classmethod
    def inject_sdk(cls, platform: str, folder: str, filename: str) -> bool:
        path = Path(folder) / f"{filename}.html"
        html = path.read_text(encoding="utf-8")
        cleaned = cls._remove_owned_blocks(html)

        if not platform or platform.lower() in ("none", "нет"):
            if cleaned != html:
                path.write_text(cleaned, encoding="utf-8")
            return True

        platform_data: PlatformSDKData | None = ResourceManager.get_platform_sdk_data(platform)
        if not platform_data:
            return False

        inject_string = f"{platform_data.sdk_script}{platform_data.sdk_init}"
        block = f"{cls.START_MARKER}<!-- added by auto-pck {platform} -->{inject_string}{cls.END_MARKER}"
        if "</head>" in cleaned:
            cleaned = cleaned.replace("</head>", f"{block}\n</head>", 1)
        else:
            cleaned += block

        path.write_text(cleaned, encoding="utf-8")
        return inject_string in cleaned
