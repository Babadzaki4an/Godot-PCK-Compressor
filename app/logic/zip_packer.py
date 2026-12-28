import os
import tempfile
import zipfile


class ZipPacker:
    @classmethod
    def create_zip(cls, folder: str, filename: str, exclude_list: list[str]) -> tuple[bool, str]:
        zip_path = os.path.join(folder, f"{filename}.zip")
        files_to_zip = []
        excluded = {item.lower() if item.startswith(".") else "." + item.lower() for item in exclude_list}
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not name.lower().endswith((".zip", ".tmp")):
                if os.path.splitext(name)[1].lower() not in excluded:
                    files_to_zip.append(name)
        if not files_to_zip:
            return False, "Нет файлов для архивации"

        fd, temp_path = tempfile.mkstemp(prefix=f".{filename}-", suffix=".zip.tmp", dir=folder)
        os.close(fd)
        try:
            with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as archive:
                for name in files_to_zip:
                    archive.write(os.path.join(folder, name), arcname=name)
            os.replace(temp_path, zip_path)
            return True, f"Создан {filename}.zip ({len(files_to_zip)} файлов)"
        except Exception as exc:
            try:
                os.remove(temp_path)
            except OSError:
                pass
            return False, f"Ошибка создания архива: {exc}"
