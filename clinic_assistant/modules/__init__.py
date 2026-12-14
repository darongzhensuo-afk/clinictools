from typing import Protocol


class ClinicModule(Protocol):
    module_id: str
    title: str

    def evaluate(self, ctx: dict) -> dict:
        ...


def get_registered_modules() -> dict:
    from modules.lab_copy import LabCopyModule
    from modules.lipid_nhi_261 import LipidNhi261Module
    from modules.sglt2i_nhi import Sglt2iNhiModule

    active = [LipidNhi261Module(), Sglt2iNhiModule(), LabCopyModule()]
    return {
        "modules": active,
        "tabs": [
            {"id": m.module_id, "title": m.title, "enabled": True}
            for m in active
        ],
    }
