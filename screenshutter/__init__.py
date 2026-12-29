"""ScreenShutter: screenshots that understand more than one monitor."""

VERSION = "1.3.0"
APP_ID = "local.screenshutter.ScreenShutter"
APP_NAME = "ScreenShutter"

# Who to ask about commercial use. This is the only place it is written in; README.md has the same sentence, and a test
# compares them. People are sent to the page: GitHub delivers no mail to the address, it only says whose page it is.
CONTACT_NAME = "Oluwabori Olaleye"
CONTACT_PAGE = "https://github.com/borexola"
REPOSITORY = "borexola/ScreenShutter"  # where releases come from
CONTACT_ADDRESS = "40204337+borexola@users.noreply.github.com"
TERMS = ("Free for private and other non-commercial use, source code included. For commercial use, contact "
         f"{CONTACT_NAME} on GitHub: {CONTACT_PAGE} ({CONTACT_ADDRESS})")
# With the page as a link, for the About window. The address is not one, on purpose.
TERMS_WITH_LINK = TERMS.replace(CONTACT_PAGE, f'<a href="{CONTACT_PAGE}">{CONTACT_PAGE}</a>')
LICENCE = (f"{TERMS_WITH_LINK}\n\nThe terms are the PolyForm Noncommercial License 1.0.0, see LICENSE.md.\n\n"
           "The parts by others that it contains or uses are listed in THIRD-PARTY.md.")
