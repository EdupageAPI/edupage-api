# `edupage-api` &middot; [![Current version on PyPI](https://img.shields.io/pypi/v/edupage-api)](https://pypi.org/project/edupage-api/) [![Supported Python versions](https://img.shields.io/pypi/pyversions/edupage-api)](https://pypi.org/project/edupage-api/) [![PyPI - Downloads](https://img.shields.io/pypi/dw/edupage-api)](https://pypistats.org/packages/edupage-api) [![CodeFactor](https://www.codefactor.io/repository/github/EdupageAPI/edupage-api/badge)](https://www.codefactor.io/repository/github/EdupageAPI/edupage-api)

Use your Edupage account from Python: timetables, grades, homework, attendance, lunches, messages and more. The library talks to the same endpoints as Edupage's website, so you don't need a browser.

# Installing
Requires Python 3.10 or newer.

You can install this library using [`pip`](https://pypi.org/project/pip/):

```
pip install edupage-api
```

# Usage

Log in with your Edupage username and password, and your school's subdomain (`SUBDOMAIN.edupage.org`):

```python
from datetime import date

from edupage_api import Edupage
from edupage_api.exceptions import BadCredentialsException, CaptchaException

# Logs out automatically at the end of the block
with Edupage() as edupage:
    try:
        second_factor = edupage.login("Username", "Password", "Your school's subdomain")
    except BadCredentialsException:
        raise SystemExit("Wrong username or password!")
    except CaptchaException:
        raise SystemExit("Captcha required!")

    if second_factor is not None:
        input("Confirm the login in the Edupage app, then press Enter...")
        second_factor.finish()

    for grade in edupage.get_grades():
        print(f"{grade.subject_name}: {grade.grade_n}")

    timetable = edupage.get_my_timetable(date.today())
    if timetable is None:
        raise SystemExit("No timetable for today")

    for lesson in timetable:
        if lesson.subject is None:
            continue

        print(f"{lesson.period}. {lesson.subject.name}")
```

There are more examples (homework, lunches, parent accounts, two-factor login with a code, ...) in the [`examples`](https://github.com/EdupageAPI/edupage-api/tree/master/examples) folder.

# Documentation
The docs are available [here](https://edupageapi.github.io/edupage-api/).

# I have a problem or an idea!

- If you find any issue with this code, or it doesn't work please, let us know by opening an [issue](https://github.com/EdupageAPI/edupage-api/issues/new/choose)!
- Feel free to suggest any other features! Just open an [issue with the _Feature Request_ tag](https://github.com/EdupageAPI/edupage-api/issues/new?labels=feature+request&template=feature_request.md&title=%5BFeature+request%5D+).
- If you, even better, have fixed the issue, added a new feature, or made something work better, please, open a [pull request](https://github.com/EdupageAPI/edupage-api/compare)!

# Discord
https://discord.gg/fg6zBu9ZAn
