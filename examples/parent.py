from datetime import date

from edupage_api import Edupage

# A parent account can have children in several schools.
with Edupage() as edupage:
    edupage.login(
        "Username (or e-mail)",
        "Password",
        "Subdomain of your school (SUBDOMAIN.edupage.org)",
    )

    for school in edupage.get_school_accounts():
        children = ", ".join(child.name for child in school.children) or "-"
        current = " (current)" if school.is_current else ""
        print(f"{school.subdomain}{current}: {children}")

    print(f"Selected after logging in: {edupage.get_selected_child()}")
    print()

    for child in edupage.get_children():
        # Switches to the child's school first, if it's another school
        edupage.switch_to_child(child)

        print(f"{child.name} ({child.subdomain}), timetable for today:")

        for lesson in edupage.get_my_timetable(date.today()):
            teacher_name = lesson.teachers[0].name if lesson.teachers else "?"
            print(f"    [{lesson.period}] {lesson.subject.name} ({teacher_name})")
