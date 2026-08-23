"""操作系统凭据存储

API Key 等敏感值不写入 settings.json，而是交给 keyring 使用当前平台的
凭据管理器（Windows Credential Manager / macOS Keychain / Linux Secret Service）。
"""

from __future__ import annotations

import keyring

_SERVICE_NAME = "AI Natsume"


class SecretStoreError(RuntimeError):
    """操作系统凭据存储不可用。"""


def get_secret(name: str) -> str | None:
    """读取一个凭据；未保存时返回 None。"""
    try:
        return keyring.get_password(_SERVICE_NAME, name)
    except Exception as e:
        raise SecretStoreError("操作系统凭据存储不可用") from e


def set_secret(name: str, value: str) -> None:
    """保存或删除一个凭据。空值表示删除。"""
    try:
        if value:
            keyring.set_password(_SERVICE_NAME, name, value)
        else:
            try:
                keyring.delete_password(_SERVICE_NAME, name)
            except Exception:
                # 未保存过该凭据时，删除操作本身可以安全忽略。
                pass
    except Exception as e:
        raise SecretStoreError("操作系统凭据存储不可用") from e
