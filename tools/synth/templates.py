"""
Form template definitions for Tally synthetic generator.
Bounding boxes expressed as fractions of image dimensions: (x, y, w, h) in [0,1].
Three templates: pantry_intake, event_signin, survey_8q.
"""

from dataclasses import dataclass, field


@dataclass
class FieldSpec:
    field_id: str
    label: str
    field_type: str  # name|phone|zip|date|integer|checkbox|address|free_text|email|city|event_name|frequency|distance|yes_no
    # Bounding box as fraction of image: (left, top, width, height)
    bbox_frac: tuple  # (x, y, w, h) each in 0–1
    blank_prob: float = 0.06
    corrected_prob: float = 0.04


@dataclass
class FormTemplate:
    template_id: str
    title: str
    image_size: tuple  # (width_px, height_px) at base resolution
    fields: list[FieldSpec] = field(default_factory=list)


# Template 1: pantry intake form
# Basic food pantry signup sheet.
PANTRY_INTAKE = FormTemplate(
    template_id="pantry_intake",
    title="Community Food Pantry — Household Registration",
    image_size=(850, 1100),
    fields=[
        FieldSpec("pi_date", "Date", "date", (0.55, 0.08, 0.38, 0.04)),
        FieldSpec("pi_firstname", "First Name", "name", (0.05, 0.15, 0.40, 0.045), corrected_prob=0),
        FieldSpec("pi_lastname", "Last Name", "name", (0.50, 0.15, 0.45, 0.045), corrected_prob=0),
        FieldSpec("pi_address", "Street Address", "address", (0.05, 0.225, 0.90, 0.045)),
        FieldSpec("pi_city", "City", "city", (0.05, 0.30, 0.50, 0.045)),
        FieldSpec("pi_zip", "ZIP", "zip", (0.60, 0.30, 0.25, 0.045)),
        FieldSpec("pi_phone", "Phone", "phone", (0.05, 0.375, 0.45, 0.045)),
        FieldSpec("pi_hhsize", "# in Household", "integer", (0.55, 0.375, 0.20, 0.045)),
        FieldSpec("pi_adults", "# Adults", "integer", (0.05, 0.45, 0.20, 0.045), corrected_prob=0),
        FieldSpec("pi_children", "# Children", "integer", (0.30, 0.45, 0.20, 0.045), corrected_prob=0),
        FieldSpec("pi_seniors", "# Seniors (65+)", "integer", (0.55, 0.45, 0.20, 0.045), corrected_prob=0),
        FieldSpec("pi_gluten", "Gluten-free needed", "checkbox", (0.05, 0.53, 0.20, 0.04)),
        FieldSpec("pi_vegetarian", "Vegetarian", "checkbox", (0.30, 0.53, 0.20, 0.04)),
        FieldSpec("pi_diabetic", "Diabetic diet", "checkbox", (0.55, 0.53, 0.20, 0.04)),
        FieldSpec("pi_notes", "Notes / Other Needs", "free_text", (0.05, 0.61, 0.90, 0.08), blank_prob=0.40),
        FieldSpec("pi_signature", "Signature", "name", (0.05, 0.73, 0.55, 0.05), corrected_prob=0),
    ],
)

# Template 2: event sign-in sheet
# A one page sign-in for community events and distributions.
EVENT_SIGNIN = FormTemplate(
    template_id="event_signin",
    title="Community Event Sign-In",
    image_size=(850, 1100),
    fields=[
        FieldSpec("es_event", "Event Name", "event_name", (0.05, 0.08, 0.60, 0.04), blank_prob=0, corrected_prob=0),
        FieldSpec("es_date", "Date", "date", (0.70, 0.08, 0.25, 0.04)),
        # Rows 1 to 8 have name, phone, email and zip.
        FieldSpec("es_r1_name", "Name (row 1)", "name", (0.05, 0.16, 0.35, 0.04)),
        FieldSpec("es_r1_phone", "Phone (row 1)", "phone", (0.42, 0.16, 0.28, 0.04), blank_prob=0.20),
        FieldSpec("es_r1_zip", "ZIP (row 1)", "zip", (0.73, 0.16, 0.22, 0.04), blank_prob=0.25),
        FieldSpec("es_r2_name", "Name (row 2)", "name", (0.05, 0.23, 0.35, 0.04), blank_prob=0.10),
        FieldSpec("es_r2_phone", "Phone (row 2)", "phone", (0.42, 0.23, 0.28, 0.04), blank_prob=0.25),
        FieldSpec("es_r2_zip", "ZIP (row 2)", "zip", (0.73, 0.23, 0.22, 0.04), blank_prob=0.30),
        FieldSpec("es_r3_name", "Name (row 3)", "name", (0.05, 0.30, 0.35, 0.04), blank_prob=0.20),
        FieldSpec("es_r3_phone", "Phone (row 3)", "phone", (0.42, 0.30, 0.28, 0.04), blank_prob=0.30),
        FieldSpec("es_r3_zip", "ZIP (row 3)", "zip", (0.73, 0.30, 0.22, 0.04), blank_prob=0.35),
        FieldSpec("es_r4_name", "Name (row 4)", "name", (0.05, 0.37, 0.35, 0.04), blank_prob=0.30),
        FieldSpec("es_r4_phone", "Phone (row 4)", "phone", (0.42, 0.37, 0.28, 0.04), blank_prob=0.40),
        FieldSpec("es_r4_zip", "ZIP (row 4)", "zip", (0.73, 0.37, 0.22, 0.04), blank_prob=0.40),
    ],
)

# Template 3: the 8 question survey
# Short survey for feedback and needs at distributions.
SURVEY_8Q = FormTemplate(
    template_id="survey_8q",
    title="Household Needs Survey",
    image_size=(850, 1100),
    fields=[
        FieldSpec("sv_date", "Date", "date", (0.65, 0.06, 0.30, 0.04)),
        FieldSpec("sv_name", "Name (optional)", "name", (0.05, 0.06, 0.55, 0.04), blank_prob=0.30),
        # Q1 to Q8 are checkboxes and text answers.
        FieldSpec("sv_q1", "Q1: How often do you visit?", "frequency", (0.05, 0.14, 0.90, 0.05), corrected_prob=0),
        FieldSpec("sv_q2a", "Q2: Need: Diapers", "checkbox", (0.05, 0.22, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q2b", "Q2: Need: Baby food", "checkbox", (0.28, 0.22, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q2c", "Q2: Need: Personal care", "checkbox", (0.51, 0.22, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q2d", "Q2: Need: Cleaning supplies", "checkbox", (0.74, 0.22, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q3", "Q3: Distance traveled to pantry", "distance", (0.05, 0.30, 0.90, 0.05), corrected_prob=0),
        FieldSpec("sv_q4", "Q4: # of months using pantry", "integer", (0.05, 0.38, 0.40, 0.05)),
        FieldSpec("sv_q5a", "Q5: Language: English", "checkbox", (0.05, 0.46, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q5b", "Q5: Language: Spanish", "checkbox", (0.28, 0.46, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q5c", "Q5: Language: Other", "checkbox", (0.51, 0.46, 0.20, 0.04), corrected_prob=0),
        FieldSpec("sv_q6", "Q6: How did you hear about us?", "free_text", (0.05, 0.54, 0.90, 0.05), blank_prob=0.30),
        FieldSpec("sv_q7", "Q7: Any suggestions?", "free_text", (0.05, 0.62, 0.90, 0.08), blank_prob=0.50),
        FieldSpec("sv_q8", "Q8: OK to contact? (Y/N)", "yes_no", (0.05, 0.74, 0.40, 0.04), blank_prob=0.04, corrected_prob=0),
    ],
)

TEMPLATES = {
    "pantry_intake": PANTRY_INTAKE,
    "event_signin": EVENT_SIGNIN,
    "survey_8q": SURVEY_8Q,
}
