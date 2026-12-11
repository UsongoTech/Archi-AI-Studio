import json
import os
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from google import genai
from google.genai import types

load_dotenv()

app = FastAPI(title="ArchiAI Studio")

allowed_origins = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "*").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")


class PlanRequest(BaseModel):
    prompt: str
    bedrooms: int = 3
    bathrooms: int = 2
    total_area: float = 140.0


def calculate_bom(rooms: list[dict], wall_height: float = 2.8, unit_cost_sqm: float = 450.0) -> dict:
    total_area = 0.0
    total_wall_area = 0.0
    warnings = []

    for r in rooms:
        w = float(r.get("width", 0))
        h = float(r.get("height", 0))
        area = round(w * h, 2)
        perimeter = 2 * (w + h)
        total_area += area
        total_wall_area += perimeter * wall_height

        if r.get("type") == "bedroom" and area < 9.0:
            warnings.append(f"{r.get('name', 'Bedroom')} ({area} m²) is below 9.0 m².")
        if r.get("type") == "bathroom" and area < 2.5:
            warnings.append(f"{r.get('name', 'Bathroom')} ({area} m²) is below 2.5 m².")

    total_area = round(total_area, 2)
    total_wall_area = round(total_wall_area, 2)

    return {
        "total_floor_area_sqm": total_area,
        "total_wall_area_sqm": total_wall_area,
        "estimated_materials": {
            "drywall_sheets_120x240": round(total_wall_area / 2.88),
            "wall_paint_liters": round(total_wall_area / 10.0, 1),
            "flooring_sqm": total_area,
        },
        "financial_estimate": {
            "unit_cost_sqm": unit_cost_sqm,
            "total_estimated_budget": round(total_area * unit_cost_sqm, 2),
        },
        "code_compliance_checks": {
            "passed": len(warnings) == 0,
            "issues": warnings,
        },
    }


@app.get("/")
def serve_frontend():
    return FileResponse("index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/v1/generate-plan")
def generate_plan(req: PlanRequest):
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY is not configured.")

    client = genai.Client(api_key=GEMINI_API_KEY)
    system_instruction = (
        "You are an expert CAD AI architect. Generate a valid residential floor plan layout in JSON. "
        "Return ONLY a JSON object with 'plan_name', 'total_area', and 'rooms'. "
        "Each room must include 'id', 'name', 'type', 'x', 'y', 'width', 'height', and 'color'."
    )
    user_prompt = f"""
Design a residential floor plan layout:
- Requirements: {req.prompt}
- Bedrooms: {req.bedrooms}
- Bathrooms: {req.bathrooms}
- Target Area: {req.total_area} sq meters

Grid constraints: Coordinates x, y, width, height must fit on a 20x20 meter grid.
Room types: 'living', 'bedroom', 'bathroom', 'kitchen', 'dining', 'garage', 'office'.
"""
    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                temperature=0.3,
            ),
        )
        plan = json.loads(response.text)
        bom = calculate_bom(plan.get("rooms", []))
        return {"success": True, "data": plan, "analysis": bom}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
