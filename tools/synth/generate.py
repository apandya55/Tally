"""Generate practice forms with fictional answers and an answer key."""

import argparse
import json
import random
from pathlib import Path

from data_gen import (
    fake_address,
    fake_checkbox,
    fake_city,
    fake_city_zip,
    fake_date,
    fake_distance,
    fake_event_name,
    fake_frequency,
    fake_household_consistent,
    fake_household_size,
    fake_name,
    fake_person,
    fake_phone,
    fake_survey_text,
    fake_yes_no,
    fake_zip,
    maybe_blank,
    maybe_corrected,
)
from renderer import apply_degradations, render_form
from templates import TEMPLATES
from tqdm import tqdm

DIFFICULTIES = ["easy", "medium", "hard"]


def generate_field_values(template_id: str, r: random.Random) -> dict:
    """
    Generate synthetic field values for a template.
    Returns dict: field_id -> (value, is_blank, is_corrected, original_value)
    """
    template = TEMPLATES[template_id]
    values = {}
    person = fake_person(r)
    household = fake_household_consistent(r)
    city, zip_code = fake_city_zip(r)

    for fs in template.fields:
        # Linked fields use the same value. Labels and ids help pick the type.
        if fs.field_id in {"pi_firstname", "pi_lastname", "pi_signature"}:
            raw = person[{"pi_firstname": 0, "pi_lastname": 1, "pi_signature": 2}[fs.field_id]]
        elif fs.field_id in {"pi_hhsize", "pi_adults", "pi_children", "pi_seniors"}:
            raw = household[{"pi_hhsize": 0, "pi_adults": 1, "pi_children": 2, "pi_seniors": 3}[fs.field_id]]
        elif fs.field_id == "pi_city":
            raw = city
        elif fs.field_id == "pi_zip":
            raw = zip_code
        elif fs.field_id == "sv_q1":
            raw = fake_frequency(r)
        elif fs.field_id == "sv_q3":
            raw = fake_distance(r)
        elif fs.field_id == "sv_q8":
            raw = fake_yes_no(r)
        elif fs.field_id == "es_event":
            raw = fake_event_name(r)
        elif fs.field_type == "name":
            raw = fake_name(r)
        elif fs.field_type == "phone":
            raw = fake_phone(r)
        elif fs.field_type == "zip":
            raw = fake_zip(r)
        elif fs.field_type == "city":
            raw = fake_city(r)
        elif fs.field_type == "event_name":
            raw = fake_event_name(r)
        elif fs.field_type == "frequency":
            raw = fake_frequency(r)
        elif fs.field_type == "distance":
            raw = fake_distance(r)
        elif fs.field_type == "yes_no":
            raw = fake_yes_no(r)
        elif fs.field_type == "address":
            raw = fake_address(r)
        elif fs.field_type == "date":
            raw = fake_date(r)
        elif fs.field_type == "integer":
            raw = (
                fake_household_size(r)
                if "size" in fs.field_id
                or "adults" in fs.field_id
                or "children" in fs.field_id
                or "seniors" in fs.field_id
                or "q4" in fs.field_id
                else str(r.randint(1, 12))
            )
        elif fs.field_type == "checkbox":
            raw = fake_checkbox(r)
        elif fs.field_type == "free_text":
            raw = fake_survey_text(r, fs.field_id)
        elif fs.field_type == "email":
            first = fake_name(r).split()[0].lower()
            raw = f"{first}{r.randint(10, 99)}@synth.test"
        else:
            raw = "???"

        # maybe leave it blank
        # Identity/counts, event names and consent stay filled in though.
        blank_prob = 0 if fs.field_id.startswith(("pi_firstname", "pi_lastname", "pi_hhsize", "pi_adults", "pi_children", "pi_seniors", "pi_signature")) or fs.field_id in {"pi_city", "pi_zip", "es_event", "sv_q8"} else fs.blank_prob
        raw, is_blank = maybe_blank(r, raw, blank_prob)

        # Maybe fix it, but only if there was an answer.
        is_corrected = False
        original_value = ""
        if not is_blank:
            original_value, is_corrected = maybe_corrected(r, raw, fs.corrected_prob)

        values[fs.field_id] = (raw, is_blank, is_corrected, original_value)

    return values


def generate_one(template_id: str, difficulty: str, seed: int, form_index: int, output_dir: Path) -> dict:
    """Generate one form image + truth JSON. Returns the truth dict."""
    r = random.Random(seed * 10000 + form_index)
    form_id = f"{template_id}_{difficulty}_{seed:04d}_{form_index:04d}"

    template = TEMPLATES[template_id]
    field_values = generate_field_values(template_id, r)

    # draw the form
    img, pixel_bboxes = render_form(template, field_values, r, font_size=20)

    # mess up the scan a bit
    img = apply_degradations(img, difficulty, r)

    # save the image
    img_path = output_dir / f"{form_id}.png"
    img.save(str(img_path), format="PNG")

    # make the answer key json
    fields_truth = []
    for fs in template.fields:
        val, is_blank, is_corrected, original_value = field_values.get(fs.field_id, ("", True, False, ""))
        px, py, pw, ph = pixel_bboxes.get(fs.field_id, (0, 0, 0, 0))
        fields_truth.append(
            {
                "field_id": fs.field_id,
                "label": fs.label,
                "field_type": fs.field_type,
                "bbox": [px, py, pw, ph],  # [x, y, w, h] in pixels
                "true_value": val,
                "original_value": original_value,
                "is_blank": is_blank,
                "is_corrected": is_corrected,
            }
        )

    truth = {
        "form_id": form_id,
        "template": template_id,
        "seed": seed,
        "form_index": form_index,
        "difficulty": difficulty,
        "image_file": str(img_path.name),
        "image_size": list(template.image_size),
        "bbox_space": "canonical_template_pixels_before_degradation",
        "fields": fields_truth,
    }

    truth_path = output_dir / f"{form_id}_truth.json"
    with open(truth_path, "w") as f:
        json.dump(truth, f, indent=2)

    return truth


def build_manifest(seed: int, forms: list[dict], output_dir: Path) -> dict:
    """Use the curated batches contract only for the checked-in sample directory."""
    sample_dir = Path(__file__).resolve().parents[2] / "samples"
    if output_dir.resolve() != sample_dir.resolve():
        return {"seed": seed, "count": len(forms), "forms": forms}

    batches = []
    for template_id, template in TEMPLATES.items():
        images = [form["image_file"] for form in forms if form["template"] == template_id]
        if not images:
            continue
        batches.append(
            {
                "id": f"{template_id}_samples",
                "title": f"{template.title} — {len(images)} sample forms",
                "template": template_id,
                "form_count": len(images),
                "story": f"Fabricated {template.title.lower()} pages generated with seed {seed}.",
                "image_files": images,
            }
        )
    return {"seed": seed, "count": len(forms), "batches": batches}


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic Tally form images with ground truth.")
    parser.add_argument("--seed", type=int, default=42, help="Base random seed")
    parser.add_argument("--count", type=int, default=9, help="Total number of forms to generate")
    parser.add_argument("--output", type=str, default=Path(__file__).resolve().parents[2] / "samples", help="Output directory")
    parser.add_argument(
        "--difficulty",
        type=str,
        default="mixed",
        choices=["easy", "medium", "hard", "mixed"],
        help="Difficulty tier. 'mixed' distributes evenly across all three.",
    )
    parser.add_argument(
        "--template",
        type=str,
        default="mixed",
        choices=list(TEMPLATES.keys()) + ["mixed"],
        help="Which template to use. 'mixed' cycles through all.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    template_ids = list(TEMPLATES.keys()) if args.template == "mixed" else [args.template]
    difficulty_pool = DIFFICULTIES if args.difficulty == "mixed" else [args.difficulty]

    print(f"Generating {args.count} forms → {output_dir}")
    print(f"Seed: {args.seed} | Templates: {template_ids} | Difficulties: {difficulty_pool}")

    manifest = []
    for i in tqdm(range(args.count), unit="form"):
        if args.template == "mixed" and args.difficulty == "mixed":
            pair_index = i % (len(template_ids) * len(difficulty_pool))
            template_id = template_ids[pair_index % len(template_ids)]
            difficulty = difficulty_pool[pair_index // len(template_ids)]
        else:
            template_id = template_ids[i % len(template_ids)]
            difficulty = difficulty_pool[i % len(difficulty_pool)]
        truth = generate_one(template_id, difficulty, args.seed, i, output_dir)
        manifest.append(
            {
                "form_id": truth["form_id"],
                "template": truth["template"],
                "difficulty": truth["difficulty"],
                "image_file": truth["image_file"],
            }
        )

    # write the manifest
    manifest_path = output_dir / "manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(build_manifest(args.seed, manifest, output_dir), f, indent=2)

    print(f"\nDone. {args.count} forms written to {output_dir}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
