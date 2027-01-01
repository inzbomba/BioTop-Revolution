"""What the AI hears when the user asks for a bold form (imagination from 0.71 up): the designer, every round of the loop and the critic.

Why (trial with a real AI, 29 December 2026, imagination 92%, "a chair that grew from one trunk"): the first design came out as an office
chair on a column with a five-armed foot, and the rounds hardly changed it. The designer took the words as a list of parts, the critic did not
know the imagination and praised what is correct, and each round was told to mend one to three flaws and to leave the rest.
The words below ask for a silhouette first. Strength stays a matter of numbers: the program checks every body in the same way.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from biotopo.engine.finish import left_alone

FORM_KEY = "form_0_10"                                               # the mark for the form, next to the general one


def bold(preferences: Optional[Dict[str, Any]]) -> bool:
    return left_alone(preferences)


def _of(lang: str, pl: str, en: str) -> str:
    return en if lang == "en" else pl


def beauty_words(lang: str = "pl") -> str:
    """Unusual is not yet beautiful (trial of 29 December 2026: a brave chair with a hoop for roots). What the eye reads as grown, in terms of axes and radii."""
    return _of(lang,
        "\nPIĘKNO (równie ważne jak śmiałość; dziwne to jeszcze nie piękne):\n"
        "- Jeden gest: całą rzecz da się narysować jedną główną linią od podłoża do końca. Reszta z niej wypływa i jest jej podporządkowana.\n"
        "- Ciągłość: konar wychodzi z pnia stycznie i skręca łagodnie, jednym łukiem. Bez załamań osi, bez prętów wstawionych w poprzek, bez części, które tylko się stykają.\n"
        "- Rodzina grubości: pień, konary i gałązki wyraźnie się różnią, każda następna o około jedną trzecią cieńsza, i każda zwęża się ku końcowi. Nic nie ma tej samej grubości na całej długości, a rura wygięta w obręcz nie jest korzeniem.\n"
        "- Rytm: powtórzenia podobne, ale nie jednakowe, o rosnących odstępach, jak żyłki liścia. Pustki między nimi mają ładny kształt, także od spodu.\n"
        "- Równowaga bez lustra: ciężar jednej strony odpowiada na wychylenie drugiej. Oko ma czuć, że rzecz stoi pewnie.\n"
        "- Płaszczyzny dla człowieka też rosną: siedzisko i oparcie mają brzeg płynny i lekko wywinięty, przechodzą w konary, a nie leżą na nich jak deska z otworem.\n"
        "- Prawdziwy brzeg płyty: `corner_mm` zaokrągla jej naroża, więc przy końcach płyta jest dużo węższa niż `width`. Obrzeże, żyłki i konary prowadź po tym łuku i kończ w płycie, nie w miejscu odciętego rogu. Otwór zostawia do brzegu i do następnego otworu co najmniej 7% szerokości płyty.\n"
        "- Każdy koniec ma swoje miejsce: dochodzi stycznie do środka innej części albo na podłogę. Wolny może być tylko koniec, który coś znaczy, jak płatek.\n"
        "- Mniej znaczy więcej: usuń każdą część, bez której gest i drogi sił zostają. Bez rogów, uszu, guzów i przypadkowych wypustek.\n"
        "- Na koniec spójrz z przodu, z boku i z góry: czy ktoś chciałby mieć to w domu? Jeśli nie, popraw linie, zanim oddasz.",
        "\nBEAUTY (as important as boldness; strange is not yet beautiful):\n"
        "- One gesture: the whole thing can be drawn with one main line from the ground to its end. The rest flows out of it and follows it.\n"
        "- Continuity: a limb leaves the trunk along its tangent and turns gently, in one arc. No kinks of an axis, no bars put across, no parts that merely touch.\n"
        "- A family of thicknesses: trunk, limbs and twigs differ clearly, each next one about a third thinner, and each tapers towards its end. Nothing keeps one thickness along its whole length, and a tube bent into a hoop is not a root.\n"
        "- Rhythm: repetitions alike but not equal, with growing distances, like the veins of a leaf. The empty spaces between them have a good shape, from below too.\n"
        "- Balance without a mirror: the weight of one side answers the lean of the other. The eye should feel that the thing stands firmly.\n"
        "- Surfaces for a person grow as well: a seat and a back have a flowing, slightly turned edge and pass into the limbs instead of lying on them like a board with a hole.\n"
        "- The real edge of a plate: `corner_mm` rounds its corners, so near its ends the plate is much narrower than `width`. Lead a rim, veins and limbs along that arc and end them in the plate, not where the cut-off corner would be. An opening leaves at least 7% of the width of the plate to the edge and to the next opening.\n"
        "- Every end has its place: it runs along the tangent into the middle of another part or to the floor. Only an end that means something may be free, like a petal.\n"
        "- Less is more: remove every part without which the gesture and the ways of the forces remain. No horns, ears, lumps or accidental stubs.\n"
        "- At the end look from the front, the side and above: would somebody want it at home? If not, correct the lines before you hand it over.")


def first_words(lang: str = "pl") -> str:
    """For the designer, before the first line is drawn."""
    return _silhouette(lang) + beauty_words(lang)


def _silhouette(lang: str) -> str:
    return _of(lang,
        "NAJPIERW SYLWETKA (śmiała fantazja, wybór użytkownika):\n"
        "- Przypomnij sobie, jak taka rzecz wygląda w sklepie. Jeżeli cień Twojego projektu można z nią pomylić, zacznij od nowa. Krzesło na jednej kolumnie z ramionami na podłodze to krzesło biurowe, choćby kolumna nazywała się pniem, a ramiona korzeniami.\n"
        "- Słowa użytkownika są obrazem, a nie spisem części. „Wyrosło z jednego pnia” znaczy, że wszystko jest jednym ciągłym wzrostem: pień może się pochylić, skręcić albo rozszczepić, konary odchodzą na różnych wysokościach i same stają się oparciem i brzegiem siedziska. Płyta przyłożona do słupka tego obrazu nie daje.\n"
        "- Rozważ trzy naprawdę różne sylwetki i narysuj tę, którą najłatwiej zapamiętać. Pokaż ją z boku i z przodu: ma być ciekawa z obu stron, z pustką, która coś znaczy.\n"
        "- Śmiałość jest w osiach, podziale i asymetrii, nie w cienkości. Każda siła ma mieć drogę do podłoża, a miejsce dla człowieka ma być wygodne: sprawdza to program.\n"
        "- W `ai_reasoning` zacznij od jednego zdania: jaka to sylwetka i czym różni się od zwykłej.",
        "THE SILHOUETTE FIRST (bold imagination, the choice of the user):\n"
        "- Recall how such a thing looks in a shop. If the shadow of your design could be taken for it, start again. A chair on one column with arms along the floor is an office chair, even when the column is called a trunk and the arms roots.\n"
        "- The words of the user are a picture, not a list of parts. “Grew from one trunk” means that everything is one continuous growth: the trunk may lean, twist or split, limbs leave it at different heights and themselves become the back and the edge of the seat. A slab put on a post does not give this picture.\n"
        "- Consider three really different silhouettes and draw the one that is easiest to remember. Think of it from the side and from the front: it should be interesting from both, with an empty space that means something.\n"
        "- Boldness lies in axes, division and asymmetry, not in thinness. Every force needs a way to the ground and the place for a person has to be comfortable: the program checks that.\n"
        "- Begin `ai_reasoning` with one sentence: what silhouette it is and how it differs from the usual one.")


def round_words(it: int, rounds: int, lang: str = "pl") -> str:
    """For the designer in a further round, in the place of "mend one to three flaws and leave the rest"."""
    last = it >= rounds
    step = _of(lang,
        "To ostatnia runda: doprowadź pomysł do końca. Dopracuj przejścia i proporcje, ale niczego nie upraszczaj ani nie prostuj." if last else "Zmiana ma być widoczna na pierwszy rzut oka: inny bieg osi, inny podział na konary albo inna pustka, a nie te same linie grubsze o kilka procent.",
        "This is the last round: bring the idea to its end. Refine the transitions and proportions, but do not simplify or straighten anything." if last else "The change has to be visible at first sight: another course of the axes, another division into limbs or another empty space, not the same lines a few percent thicker.")
    return _of(lang,
        f"ŚMIAŁA FANTAZJA, runda {it} z {rounds}. {step}\n"
        "- Jeśli sylwetka przypomina rzecz ze sklepu, narysuj ją od nowa: wolno zmienić każdą krzywą. Zostaw to, co w poprzedniej było niezwykłe.\n"
        "- Słabe miejsce lecz drogą sił: przesuń podparcie, rozdziel konar, skróć ramię. Pogrubienie zostaw na koniec.\n"
        "- Siły, wymiary dla człowieka i życzenia użytkownika zostają." + beauty_words("pl"),
        f"BOLD IMAGINATION, round {it} of {rounds}. {step}\n"
        "- If the silhouette resembles a thing from a shop, draw it anew: every curve may change. Keep what was unusual in the previous one.\n"
        "- Cure a weak place by the way of the forces: move a support, split a limb, shorten an arm. Leave thickening for the end.\n"
        "- The forces, the dimensions for a person and the wishes of the user stay." + beauty_words("en"))


def critic_words(lang: str = "pl") -> str:
    """For the critic, after its questions: these lines win where they differ."""
    return _of(lang,
        "FANTAZJA JEST ŚMIAŁA I TO WYBÓR UŻYTKOWNIKA. Tam, gdzie to przeczy pytaniom wyżej, obowiązuje poniższe:\n"
        f"- Dodaj do odpowiedzi pole `{FORM_KEY}`: ocena samej sylwetki. 9–10: jedyna w swoim rodzaju i wynika ze słów użytkownika. 5: ładna, ale znana. 2–3: można ją pomylić z rzeczą ze sklepu. Dziwna, ale brzydka też nie dostaje więcej niż 5.\n"
        "- Oceń piękno osobno i konkretnie: jeden gest, ciągłość linii, zwężanie i rodzina grubości, rytm, kształt pustek, płynne brzegi. Wskaż części, które bryłę szpecą albo są zbędne, i napisz, które usunąć.\n"
        "- Zwykła, bezpieczna sylwetka to wada numer jeden. Nazwij, z czym można ją pomylić.\n"
        "- Nie proś o prostszą, bardziej symetryczną ani „bezpieczniejszą” formę. Nie obniżaj oceny za niezwykłość.\n"
        "- Za mały zapas podaj jako fakt i zaproponuj inną drogę sił, nie samo pogrubienie.\n"
        "- W `concrete_fix_instructions` najpierw napisz, jak pójść dalej z pomysłem (które osie, który podział, która pustka), potem najwyżej dwie wady wykonania.",
        "THE IMAGINATION IS BOLD AND THIS IS THE CHOICE OF THE USER. Where it differs from the questions above, this holds:\n"
        f"- Add the field `{FORM_KEY}` to the answer: a mark for the silhouette alone. 9–10: one of a kind and following from the words of the user. 5: nice but known. 2–3: it could be taken for a thing from a shop. A strange but ugly one gets no more than 5 either.\n"
        "- Judge beauty separately and in particular: one gesture, continuity of lines, taper and the family of thicknesses, rhythm, the shape of empty spaces, flowing edges. Name the parts that spoil the body or are needless and say which to remove.\n"
        "- An ordinary, safe silhouette is flaw number one. Say what it could be taken for.\n"
        "- Do not ask for a simpler, more symmetrical or “safer” form. Do not lower the mark for being unusual.\n"
        "- Give a margin that is too small as a fact and propose another way of the forces, not only thickening.\n"
        "- In `concrete_fix_instructions` say first how to take the idea further (which axes, which division, which empty space), then at most two flaws of execution.")
