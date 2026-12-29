def prompt_recommend(
    age: int,
    education: str,
    interests: list,
    skills: list,
    roles: list,
    work_format: str = "",
    languages: list = None,
    courses_done: str = "",
) -> str:
    interests_str = ", ".join(interests) if interests else "не указаны"
    skills_str = ", ".join(skills) if skills else "нет"
    role = roles[0] if roles else "стажёр"
    languages = languages or []
    lang_str = ", ".join(languages) if languages else "не указаны"
    extra = f" Формат работы: {work_format}. Языки: {lang_str}."
    if courses_done and courses_done.strip().lower() not in ("нет", "-", "не"):
        extra += f" Уже проходил: {courses_done[:200]}."

    return (
        f"Человеку {age} лет, обучение: {education}. "
        f"Интересы: {interests_str}. Навыки: {skills_str}.{extra}\n"
        f"Лучшая позиция для него: «{role}».\n\n"
        f"Почему это подходит и что сделать на этой неделе чтобы начать (2–3 предложения):\n"
    )


def prompt_career_plan(
    age: int,
    education: str,
    skills: list,
    role: str,
    grow: list,
    path: str,
    courses_suggest: list,
    courses_done: str = "",
) -> str:
    skills_str = ", ".join(skills) if skills else "базовые"
    grow_str = ", ".join(grow) if grow else "навыки по специальности"
    cs = ", ".join(courses_suggest[:5]) if courses_suggest else "онлайн-курсы по профессии"
    done = ""
    if courses_done and courses_done.strip().lower() not in ("нет", "-", "не"):
        done = f" Уже есть обучение: {courses_done[:200]}."

    return (
        f"План для {age}-летнего студента ({education}) чтобы стать «{role}».\n"
        f"Есть: {skills_str}. Надо освоить: {grow_str}.{done}\n"
        f"Трек роста: {path}.\n"
        f"Идеи курсов и ресурсов: {cs}.\n\n"
        f"6-месячный план (конкретные шаги, бесплатные ресурсы):\n\n"
        f"Месяц 1–2: "
    )
