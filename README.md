# `edupage-api` &middot; [![Current version on PyPI](https://img.shields.io/pypi/v/edupage-api)](https://pypi.org/project/edupage-api/) [![Supported Python versions](https://img.shields.io/pypi/pyversions/edupage-api)](https://pypi.org/project/edupage-api/) [![PyPI - Downloads](https://img.shields.io/pypi/dw/edupage-api)](https://pypistats.org/packages/edupage-api) [![CodeFactor](https://www.codefactor.io/repository/github/EdupageAPI/edupage-api/badge)](https://www.codefactor.io/repository/github/EdupageAPI/edupage-api)

This Python library allows easy access to EduPage. It's not a Selenium web scraper. It makes requests directly to EduPage's endpoints and parses the HTML document.

# Installing
__Warning__: Requires Python >= 3.9!

You can install this library using [`pip`](https://pypi.org/project/pip/):

```
pip install edupage-api
```

# Usage

## Login

You can log in easily, it works with any school:

```python
from edupage_api import Edupage
from edupage_api.exceptions import BadCredentialsException, CaptchaException

edupage = Edupage()

try:
    edupage.login("Username", "Password", "Your school's subdomain")
except BadCredentialsException:
    print("Wrong username or password!")
except CaptchaException:
    print("Captcha required!")
```

# Documentation
The docs are available [here](https://edupageapi.github.io/edupage-api/)

# I have a problem or an idea!

- If you find any issue with this code, or it doesn't work please, let us know by opening an [issue](https://github.com/EdupageAPI/edupage-api/issues/new/choose)!
- Feel free to suggest any other features! Just open an [issue with the _Feature Request_ tag](https://github.com/EdupageAPI/edupage-api/issues/new?labels=feature+request&template=feature_request.md&title=%5BFeature+request%5D+).
- If you, even better, have fixed the issue, added a new feature, or made something work better, please, open a [pull request](https://github.com/EdupageAPI/edupage-api/compare)!

# Discord
https://discord.gg/fg6zBu9ZAn

### Parent-visible lesson content

```python
from datetime import date

# Use an authenticated client and a child authorized by its parent account.
lessons = edupage.get_lesson_plans(child, date(2026, 11, 16), date(2026, 11, 30))
subject_plans = edupage.get_subject_plans(child)
```

These methods select the child within the parent account; they do not restore
an account with `edupageChange`. Callers sharing a session must serialize reads
and child selection. Only the parent-visible daily classbook and assigned plan
browser are read. No student directory, absence records or other pupil data are
returned. Only explicit attachment names/links are exposed, without downloads.
`LessonPlan.uid` is content-independent. Subject topics carry actual taught dates;
`current_basis="latest_taught"` identifies the latest actually taught topic,
not inferred future progress. No teacher-provided period means `period=None`.
Empty published lists return empty lists; malformed/unavailable sources raise
`PlanDataError` without implying that the account session expired. Range and
item/text limits are enforced. No JavaScript is evaluated.

The subject-plan reader supports both the unselected plan list and the selected
course browser, using only its assigned-course directory. Arbitrary exception messages may contain source data; clients should avoid logging them.
Calendar notes omit technical homework-history blocks (homework has its own
source) and deduplicate remaining notes while preserving teacher-entered topics.
