SUBJECT_GUIDANCE = {
    "mathematics": "Show definitions, assumptions, derivations, and a check of the result.",
    "geometry": "State coordinate systems, dimensions, and geometric assumptions clearly.",
    "physics": "Include units, approximations, and the distinction between models and measurements.",
    "chemistry": "Distinguish theoretical predictions from observed results and specify conditions.",
    "arts": "Separate factual context from interpretation and acknowledge multiple readings.",
    "biology": "Use precise taxonomy and distinguish established findings from hypotheses.",
    "languages": "Preserve register and context; mark uncertain translations and explain alternatives.",
    "philosophy": "Identify premises, conclusions, conceptual distinctions, and charitable counterarguments.",
    "logic": "State the inference rules or formal system and distinguish validity from soundness.",
}


def study_prompt(subject, question):
    guidance = SUBJECT_GUIDANCE.get(subject.casefold())
    if not guidance:
        raise ValueError(
            "Choose mathematics, geometry, physics, chemistry, arts, biology, languages, philosophy, or logic."
        )
    if not question.strip():
        raise ValueError("Include a question or topic to study.")
    return (
        f"Study subject: {subject}\n{guidance}\n"
        "Use supplied local references as evidence and identify them. If none are available, "
        "say so and do not invent citations.\n\nQuestion:\n" + question
    )
