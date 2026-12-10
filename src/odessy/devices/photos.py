"""Make a stored camera photo available to the active model turn."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPhoto:
    job_id: str
    image: bytes
    media_type: str


_turn_photos: ContextVar[dict[str, ModelPhoto] | None] = ContextVar('turn_device_photos', default=None)


@contextmanager
def device_photo_scope():
    token = _turn_photos.set({})
    try:
        yield
    finally:
        _turn_photos.reset(token)


def expose_photo(photo: ModelPhoto) -> bool:
    photos = _turn_photos.get()
    if photos is None or (photos and photo.job_id not in photos):
        return False
    photos[photo.job_id] = photo
    return True


def observation_photo(observation) -> ModelPhoto | None:
    if observation.request.name != 'device.photo' or observation.result.get('status') != 'ok':
        return None
    photos = _turn_photos.get()
    job_id = observation.result.get('photo_job_id')
    return photos.get(job_id) if photos and isinstance(job_id, str) else None
