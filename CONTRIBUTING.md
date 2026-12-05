# Contributing to edupage-api

Thank you for helping! Bug reports, fixes and new features are all welcome.

By taking part, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md). The library's documentation is at https://edupageapi.github.io/edupage-api.

## Reporting a bug

Use the bug report template and include:

- the code that fails, and the full traceback,
- the edupage-api and Python versions,
- your account type (student, parent or teacher), if it matters.

Before you post anything, remove passwords, cookies and tokens, and redact names, IDs, school subdomains and message contents from logs and API responses. Edupage data often belongs to students who are minors. See [Personal Data and Credentials](CODE_OF_CONDUCT.md#personal-data-and-credentials).

## Pull requests

- Keep each pull request to one fix or feature. Don't reformat or rewrite code unrelated to the pull request.
- Add a regression test that fails without your change. Never put real credentials or real Edupage data in tests. Keep the structure of the real responses, but remove personal information.
- Write the title as a short imperative sentence that names the method, and the issue it fixes, if any: `Accept numeric numberinclass in get_students(), fixes #140`.
- In the description, start with `Fixes #N.` if there is an issue, then explain what was wrong and what your change does. If users have to change their code, say so, and show an example.

## Code style

### Structure

- `Edupage` in `edupage_api/__init__.py` is a thin, documented facade. Each method calls into a module, for example `return Grades(self).get_grades(...)`.
- Each area (grades, timetables, lunches, ...) is one file: dataclasses and enums first, then a `Module` subclass that fetches and parses the data.
- Shared helpers live in `ModuleHelper`, `DbiHelper` and `RequestUtil`. Exceptions live in `exceptions.py`.
- Methods that need a login use `@ModuleHelper.logged_in`.

### Writing code

- Write code that explains itself. Comment only what the code can't say: a quirk of Edupage's responses, an example of the markup being parsed, or why something surprising is deliberate.
- Use English names, and convert Edupage's Slovak keys at the boundary, for example `p_vaha` becomes `importance`.
- Be explicit: write `if x is None` rather than `if x` when you mean `None`, and use the default parameter of `dict.get()` rather than `or`.
- Parse pages with string methods such as `split`. Avoid regular expressions unless there is no simpler way.
- Don't add dependencies or logging (unless absolutely necessary).
- Use modern type syntax: `list[EduTeacher | UnknownTeacher] | None`, not `Optional` or `Union`.
- Write docstrings for public methods in Google style, with `Args`, `Returns` and `Raises`.

### Handling Edupage's data

- Edupage's responses are inconsistent: the same field can be a string or a number, missing, or an empty array instead of an object. Handle those cases instead of assuming one shape.
- One bad item shouldn't make a whole list fail. Skip it, or return a placeholder type. `UnknownTeacher` in `people.py` is a good example.
- Return `None` when data isn't available, and raise one of the exceptions in `exceptions.py` when a request fails.

Some older code doesn't follow these rules (bare `except:`, `type(x) ==` checks, `Optional` types). Don't copy these patterns into new code.
