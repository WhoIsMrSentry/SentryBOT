from __future__ import annotations
from fastapi import APIRouter, HTTPException
from typing import Any

from modules.vlm_bridge.services.person_identity import RELATIONSHIP_TYPES


_WHY_NOT = {
    "no_name": "Kaydetmek için bir ad gerekli.",
    "no_face": "Şu an kamerada net bir yüz görünmüyor; kişi kameraya yakından bakmalı.",
    "several_faces": "Kamerada birden fazla yüz var; kaydedilecek kişi tek başına görünmeli.",
    "face_of_owner": "Kamerada yalnız robotun sahibi görünüyor; kaydedilecek kişi kameraya bakmalı.",
    "other_face": "Bu ad robotun sahibine ait ve görünen yüz ona benzemiyor; kayıt yapılmadı.",
    "no_recognition": "Yüz tanıma modelleri yüklü değil.",
}


def _learn_face(processor: Any, name: str) -> dict:
    learned = processor.learn_face(name)
    said = f"{name} artık yüzünden tanınıyor ({learned['samples']} örnek)." if learned["ok"] else _WHY_NOT[learned["reason"]]
    return {**learned, "message": said}


def get_person_router(processor: Any, base_url: str) -> APIRouter:
    r = APIRouter(tags=["vlm-person"])

    @r.post("/person/remember", tags=["vision"], summary="Remember/store person with relationship")
    def remember_person(body: dict):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        if not processor.person_identity:
            raise HTTPException(status_code=501, detail="Person identity system not available")

        name = body.get("name", "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="name required")

        relationship = str(body.get("relationship") or "").strip().lower()
        rec = processor.person_identity.remember_person(
            name,
            relationship=relationship if relationship in RELATIONSHIP_TYPES else "known",
            recognition_level=int(body.get("recognition_level", -1)),
        )
        face = {"face": _learn_face(processor, name)} if body.get("face") else {}  # "bu Ayşe": they stand in front of the camera
        return {
            "ok": True,
            "person_id": rec.person_id,
            "name": rec.name,
            "recognition_level": rec.recognition_level,
            "relationship": rec.relationship,
            **face,
        }

    @r.post("/person/relationship", tags=["vision"], summary="Update person's relationship/recognition level")
    def update_person_relationship(body: dict):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        if not processor.person_identity:
            raise HTTPException(status_code=501, detail="Person identity system not available")

        person_id = body.get("person_id", "").strip()
        name = body.get("name", "").strip()
        relationship = body.get("relationship", "")
        recognition_level = body.get("recognition_level", -1)

        if not person_id and not name:
            raise HTTPException(status_code=400, detail="person_id or name required")

        rec = processor.person_identity.update_relationship_by_name_or_id(
            person_id=person_id,
            name=name,
            relationship=relationship,
            recognition_level=int(recognition_level),
        )
        if rec is not None:
            return {"ok": True, "person_id": rec.person_id, "name": rec.name}

        return {"ok": False, "error": "person not found"}

    @r.get("/person/{name}", tags=["vision"], summary="Get person memory record by name")
    def get_person(name: str):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        if not processor.person_identity:
            raise HTTPException(status_code=501, detail="Person identity system not available")

        rec = processor.person_identity.get_person(name)
        if rec is None:
            return {"ok": False, "error": "person not found"}
        return {"ok": True, "person": rec.to_dict()}

    @r.get("/people", tags=["vision"], summary="List all remembered people")
    def list_people():
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        if not processor.person_identity:
            return {"people": []}

        return {"people": processor.person_identity.list_people()}

    @r.post("/memory/chat", tags=["memory"], summary="Append chat to person's memory")
    def memory_chat(person: str, text: str, role: str = "assistant"):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        processor.record_chat(person, text, role)
        return {"ok": True}

    @r.get("/memory/person", tags=["memory"], summary="Get person memory record")
    def memory_get(person: str):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        rec = processor.memory.get_person(person)
        return {"person": person, "record": rec}

    @r.get("/memory/people", tags=["memory"], summary="List people in memory")
    def memory_list():
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        return {"people": processor.memory.list_people()}

    @r.post("/faces/register", tags=["faces"], summary="Learn the face in front of the camera")
    def register_face(name: str):
        if not processor:
            raise HTTPException(status_code=503, detail="Vision processor not initialized")
        learned = _learn_face(processor, name)
        return {"status": "success" if learned["ok"] else "failed", **learned}

    @r.get("/faces", tags=["faces"], summary="List known faces")
    def list_faces():
        if not processor or not processor.face_manager:
            return {"faces": []}
        return {"faces": processor.face_manager.known_face_names}

    return r
