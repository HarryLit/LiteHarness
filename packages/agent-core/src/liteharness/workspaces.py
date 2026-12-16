"""项目允许访问的文件夹；路径解析统一校验解析后的真实位置。"""
from pathlib import Path


class OutsideWorkspace(ValueError):
    pass


class WorkspaceScope:
    def __init__(self, folders):
        self.roots = tuple(Path(folder).resolve() for folder in folders)
        if not self.roots:
            raise ValueError("至少需要一个工作文件夹。")

    def resolve(self, path: str, folder: str = "", *, explicit=False, full_access=False):
        if explicit and not folder:
            raise ValueError("请传入 folder，明确选择项目中的目标文件夹。")
        if folder and not Path(folder).expanduser().is_absolute():
            raise ValueError("folder 必须传入允许文件夹的绝对路径。")
        root = Path(folder).expanduser().resolve() if folder else self.roots[0]
        if not full_access and root not in self.roots:
            raise OutsideWorkspace("folder 必须是当前会话允许的文件夹之一。")
        value = Path(path).expanduser()
        target = (value if value.is_absolute() else root / value).resolve()
        if not full_access and not target.is_relative_to(root) and (
            folder or not any(target.is_relative_to(item) for item in self.roots)
        ):
            raise OutsideWorkspace("操作路径超出当前会话允许的文件夹。")
        return target
