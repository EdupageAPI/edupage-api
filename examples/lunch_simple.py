from datetime import date

from edupage_api import Edupage

with Edupage() as edupage:
    edupage.login_auto("Username (or e-mail)", "Password")
    meals = edupage.get_meals(date.today())

    if meals is None:
        print("No meals available today.")
    else:
        if meals.lunch is not None:
            print(meals.lunch.menus)

        if meals.snack is not None:
            print(meals.snack.menus)
            # I don't want a snack for today!
            meals.snack.sign_off(edupage)
