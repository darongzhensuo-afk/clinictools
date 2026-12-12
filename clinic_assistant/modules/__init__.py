from typing import Protocol


class ClinicModule(Protocol):
    module_id: str
    title: str

    def evaluate(self, ctx: dict) -> dict:
        ...


def get_registered_modules() -> list[dict]:
    from modules.lipid_nhi_261 import LipidNhi261Module

    active = [LipidNhi261Module()]
    return {
        "modules": active,
        "tabs": [
            {"id": m.module_id, "title": m.title, "enabled": True}
            for m in active
        ] + [
            {"id": "sglt2i_future", "title": "SGLT2i / 慢性病 (預留)", "enabled": False},
        ],
    }
