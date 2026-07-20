"""Pydantic models converting an LLM-authored recipe into the Cookidoo PATCH payload.

The LLM supplies structured semantics only (times, temperatures, speeds); these
models render the German Thermomix notation and compute all annotation offsets.
"""

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

Temperature = Annotated[int, Field(ge=37, le=120)] | Literal["varoma"]


def _validate_speed(value: float) -> float:
    if not 0.5 <= value <= 10 or not (value * 2).is_integer():
        raise ValueError("speed must be between 0.5 and 10 in half steps")
    return value


Speed = Annotated[float, AfterValidator(_validate_speed)] | Literal["turbo", "ruehrstufe"]


def _format_speed(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return str(value)


def _format_time(seconds: int) -> str:
    minutes, rest = divmod(seconds, 60)
    if minutes == 0:
        return f"{rest} Sek."
    if rest == 0:
        return f"{minutes} Min."
    return f"{minutes} Min. {rest} Sek."


class Ingredient(BaseModel):
    name: str = Field(min_length=1)
    quantity: str | None = None
    unit: str | None = None

    def to_text(self) -> str:
        parts = (self.quantity, self.unit, self.name)
        return " ".join(part for part in parts if part)


class RecipeStep(BaseModel):
    text: str = Field(min_length=1, description="Step text without settings notation")
    time_seconds: int | None = Field(default=None, ge=1, le=86400)
    temperature: Temperature | None = None
    speed: Speed | None = None
    reverse: bool = False

    def settings_text(self) -> str | None:
        parts: list[str] = []
        if self.time_seconds is not None:
            parts.append(_format_time(self.time_seconds))
        if self.temperature is not None:
            parts.append("Varoma" if self.temperature == "varoma" else f"{self.temperature}°C")
        if self.reverse:
            parts.append("Linkslauf")
        if self.speed == "turbo":
            parts.append("Turbo")
        elif self.speed == "ruehrstufe":
            parts.append("Rührstufe")
        elif self.speed is not None:
            parts.append(f"Stufe {_format_speed(self.speed).replace('.', ',')}")
        return "/".join(parts) if parts else None

    def full_text(self) -> str:
        settings = self.settings_text()
        return f"{self.text} {settings}" if settings else self.text

    def to_instruction(self, ingredients: list[Ingredient]) -> dict:
        annotations = []
        settings = self.settings_text()
        tts_data = self._tts_data()
        # Reverse (Linkslauf) has no field in the TTS data schema; a step with
        # only such settings must not emit an annotation with empty data.
        if settings is not None and tts_data:
            annotations.append(
                {
                    "type": "TTS",
                    "position": {"offset": len(self.text) + 1, "length": len(settings)},
                    "data": tts_data,
                }
            )
        annotations.extend(self._ingredient_annotations(ingredients))
        return {
            "type": "STEP",
            "text": self.full_text(),
            "annotations": annotations,
            "missedUsages": [],
        }

    def _tts_data(self) -> dict:
        # Allowed speed values were probed against the live PATCH validation
        # on 2026-07-19: numeric half steps and "soft" pass, any turbo
        # spelling is rejected, so turbo stays text-only.
        data: dict = {}
        if self.speed == "ruehrstufe":
            data["speed"] = "soft"
        elif isinstance(self.speed, float):
            data["speed"] = _format_speed(self.speed)
        if self.time_seconds is not None:
            data["time"] = self.time_seconds
        if self.temperature is not None:
            value = "varoma" if self.temperature == "varoma" else str(self.temperature)
            data["temperature"] = {"value": value, "unit": "C"}
        return data

    def _ingredient_annotations(self, ingredients: list[Ingredient]) -> list[dict]:
        annotations = []
        claimed: list[tuple[int, int]] = []
        for ingredient in ingredients:
            match = self._find_ingredient(ingredient.name, claimed)
            if match is None:
                continue
            claimed.append(match)
            offset, end = match
            annotations.append(
                {
                    "type": "INGREDIENT",
                    "position": {"offset": offset, "length": end - offset},
                    # Write contract: description is a plain string; Cookidoo
                    # enriches it into {text, annotations} on read.
                    "data": {"description": ingredient.to_text()},
                }
            )
        return annotations

    def _find_ingredient(
        self, name: str, claimed: list[tuple[int, int]]
    ) -> tuple[int, int] | None:
        # Qualifiers like "(optional)" or ", gewuerfelt" rarely reappear in
        # the step text, so the name stripped of them is tried as fallback.
        core = re.sub(r"\s*\([^)]*\)", "", name).split(",")[0].strip()
        for candidate in dict.fromkeys((name, core)):
            if not candidate:
                continue
            # Match on word boundaries only, so a short name like "Ei" does
            # not match inside unrelated words like "eine" or "einruehren".
            pattern = rf"(?<!\w){re.escape(candidate)}(?!\w)"
            for match in re.finditer(pattern, self.text, re.IGNORECASE):
                overlaps = any(
                    match.start() < end and start < match.end()
                    for start, end in claimed
                )
                if not overlaps:
                    return (match.start(), match.end())
        return None


class Recipe(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    ingredients: list[Ingredient] = Field(min_length=1)
    steps: list[RecipeStep] = Field(min_length=1)
    servings: int = Field(default=4, ge=1, le=20)
    prep_time_minutes: int = Field(default=30, ge=1, le=1440)
    total_time_minutes: int = Field(default=60, ge=1, le=1440)
    hints: list[str] = Field(default_factory=list)

    def to_payload(self, thermomix_model: str = "TM7") -> dict:
        return {
            "name": self.name,
            "image": None,
            "isImageOwnedByUser": False,
            "tools": [thermomix_model],
            "yield": {"value": self.servings, "unitText": "portion"},
            "prepTime": self.prep_time_minutes * 60,
            "cookTime": 0,
            "totalTime": self.total_time_minutes * 60,
            "ingredients": [
                {"type": "INGREDIENT", "text": ingredient.to_text()}
                for ingredient in self.ingredients
            ],
            "instructions": [step.to_instruction(self.ingredients) for step in self.steps],
            "hints": "\n".join(self.hints),
            "workStatus": "PRIVATE",
            "recipeMetadata": {"requiresAnnotationsCheck": False},
        }
