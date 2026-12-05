"""Real gettext catalogues in private scratch; no GTK construction or installed app."""

import builtins
import gettext
import locale
import os
from pathlib import Path
import subprocess

import pytest

from common.oh_no_parent_control_ui.localization import DOMAIN, load_translations
from common.oh_no_parent_control_ui.languages import (
    SUPPORTED_LANGUAGES, language_direction, language_matches, supported_language,
)
from tests.support.paths import ROOT


def make_catalogues(root, *arguments):
    return subprocess.run(
        ["make", "--no-print-directory", "-f", str(ROOT / "Makefile"), *arguments],
        cwd=root, capture_output=True, text=True, timeout=30,
    )


@pytest.fixture
def catalogues(tmp_path):
    po = tmp_path / "po"
    po.mkdir()
    header = (ROOT / "po/en.po").read_text(encoding="utf-8")
    entries = {
        "fr": '''
msgid "Hello"
msgstr "Bonjour"

msgctxt "verb"
msgid "Open"
msgstr "Ouvrir"

msgctxt "adjective"
msgid "Open"
msgstr "Ouvert"

#, python-format
msgid "Hello, %(name)s"
msgstr "Bonjour, %(name)s"

#, fuzzy
msgid "Draft"
msgstr "Brouillon"
''',
        "ru": '''
msgid "minute"
msgid_plural "minutes"
msgstr[0] "минута"
msgstr[1] "минуты"
msgstr[2] "минут"

msgctxt "remaining"
msgid "minute"
msgid_plural "minutes"
msgstr[0] "осталась минута"
msgstr[1] "остались минуты"
msgstr[2] "осталось минут"
''',
        "pt_BR": 'msgid "Hello"\nmsgstr "Olá"\n',
        "pt": 'msgid "Hello"\nmsgstr "Olá, Portugal"\n',
        "zh_Hans": 'msgid "Hello"\nmsgstr "你好"\n',
        "zh_Hant": 'msgid "Hello"\nmsgstr "您好"\n',
    }
    for language, messages in entries.items():
        metadata = header.replace('Language: en', f'Language: {language}')
        if language == "ru":
            metadata = metadata.replace(
                'nplurals=2; plural=(n != 1);',
                'nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : '
                'n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);',
            )
        (po / f"{language}.po").write_text(metadata + "\n" + messages, encoding="utf-8")
    result = make_catalogues(tmp_path, "translations", "LOCALE_OUTPUT=locale")
    assert result.returncode == 0, result.stdout + result.stderr
    return tmp_path / "locale"


@pytest.mark.parametrize("saved,session,expected", [
    ("fr-CA", ["de_DE"], "Bonjour"),
    ("", ["fr_CA.UTF-8", "C"], "Bonjour"),
    ("pt-PT", [], "Olá, Portugal"),
    ("", ["pt_PT.UTF-8"], "Olá, Portugal"),
    ("pt-BR", [], "Olá"),
    ("zh-Hant-TW", [], "您好"),
    ("", ["zh_TW.UTF-8"], "您好"),
    ("zh-Hans-TW", [], "你好"),
    ("de", ["fr_FR"], "Hello"),  # Supported choice, catalogue not shipped.
    ("zz-future", ["fr_FR"], "Hello"),
    ("", ["zz_ZZ", "fr_FR"], "Hello"),
    ("../../fr", [], "Hello"),
    ("", [], "Hello"),
])
def test_selection_and_fallback(catalogues, saved, session, expected):
    translations = load_translations(saved, iter(session), localedir=catalogues)
    assert translations.gettext("Hello") == expected
    assert translations.gettext("Untranslated") == "Untranslated"


def test_context_unicode_and_named_formatting(catalogues):
    translations = load_translations("fr", localedir=catalogues)
    assert translations.pgettext("verb", "Open") == "Ouvrir"
    assert translations.pgettext("adjective", "Open") == "Ouvert"
    assert translations.pgettext("unknown", "Open") == "Open"
    assert translations.gettext("Hello, %(name)s") % {"name": "Zoë"} == "Bonjour, Zoë"
    assert translations.gettext("Draft") == "Draft"  # Fuzzy entries never ship.


@pytest.mark.parametrize('inventory', ('selected', 'other', 'basic'))
def test_kiosk_agent_environment_drives_native_gettext(catalogues, inventory):
    import shutil
    from oh_no_parent_control_kiosk.agent_locale import agent_environment, installed_locales
    native = catalogues / 'zh_CN' / 'LC_MESSAGES'
    native.mkdir(parents=True)
    shutil.copyfile(catalogues / 'zh_Hans' / 'LC_MESSAGES' / (DOMAIN + '.mo'),
                    native / (DOMAIN + '.mo'))
    environment = dict(os.environ, TEXTDOMAINDIR=str(catalogues))
    available = installed_locales()
    if inventory == 'basic':
        available = tuple(value for value in available
                          if value.lower() in ('c', 'c.utf8', 'c.utf-8', 'posix'))
    elif inventory == 'other':
        available = tuple(value for value in available if supported_language(value) != 'zh-Hans')
    environment.update(line.split('=', 1) for line in agent_environment(
        'zh-Hans', '', available).splitlines())
    result = subprocess.run(['gettext', '--domain=' + DOMAIN, 'Hello'],
                            env=environment, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ('Hello' if inventory == 'basic' else '你好')


def test_unset_kiosk_preference_uses_child_desktop_for_polkit_message(catalogues, monkeypatch):
    from dataclasses import replace
    from unittest.mock import patch
    from oh_no_parent_control import core
    from tests.support.broker import Accounts, Authorizer, Preferences, make_broker
    accounts, preferences, authorizer = Accounts(), Preferences(), Authorizer('denied')
    accounts.users[1001] = replace(accounts.users[1001], desktop_language='zh_CN.UTF-8')
    monkeypatch.setattr(core, 'load_translations', lambda saved, session=():
                        load_translations(saved, session, localedir=catalogues))
    broker = make_broker(accounts=accounts, preferences=preferences, authorizer=authorizer)
    with patch.object(core, 'load_translations', wraps=core.load_translations) as load:
        broker.request_access(991, ':1.42', 1001, 1003, 300, False)
    load.assert_called_once_with('', ('zh_CN.UTF-8',))
    assert preferences.load(1001)['personal']['language'] == ''


def test_language_specific_plural_rules(catalogues):
    translations = load_translations("ru", localedir=catalogues)
    for number, expected, contextual in (
        (0, "минут", "осталось минут"),
        (1, "минута", "осталась минута"),
        (2, "минуты", "остались минуты"),
        (5, "минут", "осталось минут"),
        (11, "минут", "осталось минут"),
        (21, "минута", "осталась минута"),
    ):
        assert translations.ngettext("minute", "minutes", number) == expected
        assert translations.npgettext("remaining", "minute", "minutes", number) == contextual


def test_missing_catalogue_provides_all_standard_methods(tmp_path):
    translations = load_translations("fr", localedir=tmp_path)
    assert isinstance(translations, gettext.NullTranslations)
    assert translations.gettext("Hello") == "Hello"
    assert translations.pgettext("verb", "Open") == "Open"
    for number in (0, 1, 2):
        expected = "minute" if number == 1 else "minutes"
        assert translations.ngettext("minute", "minutes", number) == expected
        assert translations.npgettext("remaining", "minute", "minutes", number) == expected


def test_user_objects_do_not_share_language_or_change_process_state(catalogues, monkeypatch):
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.setenv(name, "fr_FR.UTF-8")
    before_environment = dict(os.environ)
    before_locale = locale.setlocale(locale.LC_ALL)
    sentinel = object()
    monkeypatch.setattr(builtins, "_", sentinel, raising=False)
    french = load_translations("fr", localedir=catalogues)
    portuguese = load_translations("pt-BR", localedir=catalogues)
    for _ in range(3):
        assert french.gettext("Hello") == "Bonjour"
        assert portuguese.gettext("Hello") == "Olá"
        assert load_translations(localedir=catalogues).gettext("Hello") == "Hello"
    assert builtins._ is sentinel
    assert dict(os.environ) == before_environment
    assert locale.setlocale(locale.LC_ALL) == before_locale


def test_corrupt_catalogue_is_reported(tmp_path):
    catalogue = tmp_path / "fr/LC_MESSAGES" / f"{DOMAIN}.mo"
    catalogue.parent.mkdir(parents=True)
    catalogue.write_bytes(b"not a gettext catalogue")
    with pytest.raises(OSError):
        load_translations("fr", localedir=tmp_path)


def test_build_refuses_broken_format_without_replacing_catalogue(catalogues):
    root = catalogues.parent
    source = root / "po/fr.po"
    source.write_text(source.read_text().replace('Bonjour, %(name)s', 'Bonjour, %(other)s'))
    target = catalogues / "fr/LC_MESSAGES" / f"{DOMAIN}.mo"
    before = target.read_bytes()
    result = make_catalogues(root, "-B", "translations", "LOCALE_OUTPUT=locale")
    assert result.returncode != 0
    assert "format" in result.stderr
    assert target.read_bytes() == before
    assert not Path(str(target) + ".tmp").exists()


def test_extraction_includes_marked_python_and_javascript_only(tmp_path):
    (tmp_path / "messages.py").write_text('''
# Translators: A button action.
_("Continue")
pgettext("verb", "Open")
ngettext("%(count)d minute", "%(count)d minutes", count)
npgettext("remaining", "minute", "minutes", count)
logger.info("Unlocalized diagnostic")
''')
    (tmp_path / "messages.mjs").write_text('''
_("Request time");
ngettext("One request", "Many requests", count);
console.log("Another diagnostic");
''')
    result = make_catalogues(
        tmp_path, "update-pot", "I18N_PYTHON_SOURCES=messages.py",
        "I18N_JS_SOURCES=messages.mjs", "POTFILE=messages.pot",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    template = (tmp_path / "messages.pot").read_text()
    for fragment in ('msgid "Continue"', 'msgid "Request time"', 'msgctxt "verb"',
                     'msgctxt "remaining"', 'msgid_plural "%(count)d minutes"',
                     'msgid_plural "Many requests"', '#. Translators: A button action.',
                     '#, python-format'):
        assert fragment in template
    assert "diagnostic" not in template


def test_production_extraction_and_catalogue_checks(tmp_path):
    result = make_catalogues(ROOT, "update-pot", f"POTFILE={tmp_path / 'product.pot'}")
    assert result.returncode == 0, result.stdout + result.stderr
    result = make_catalogues(ROOT, "check-translations")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture(scope='module')
def production_catalogues(tmp_path_factory):
    destination = tmp_path_factory.mktemp('localization-review')
    result = make_catalogues(ROOT, 'translations', f'LOCALE_OUTPUT={destination}')
    assert result.returncode == 0, result.stdout + result.stderr
    return destination


def test_catalogue_choices_have_unique_ids_names_and_packaged_metadata(production_catalogues):
    import re
    from common.oh_no_parent_control_ui import messages as m
    ids = [language for language, _name in SUPPORTED_LANGUAGES]
    assert len(ids) == len(set(ids))
    assert ids[:10] == ['en', 'de', 'es', 'fr', 'pt-BR', 'zh-Hans', 'ru', 'it', 'pl', 'ja']
    for language, native_name in SUPPORTED_LANGUAGES:
        assert re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z]{2,4})?', language)
        assert native_name.strip() == native_name and native_name
        assert language_direction(language) in ('ltr', 'rtl')
        assert (ROOT / 'po' / (language.replace('-', '_') + '.po')).is_file()
        translations = load_translations(language, localedir=production_catalogues)
        assert isinstance(translations, gettext.GNUTranslations), language
        assert translations.info()['language'] == language.replace('-', '_')
        assert translations.gettext('Untranslated') == 'Untranslated'
        assert translations.gettext('Search languages') != 'Search languages' or language == 'en'
        # The balance captions, and the hints that say the screen locks when game time ends.
        for label in (m.DAILY_ALLOWANCE_LEFT, m.ONE_TIME_GRANT_LEFT, m.TOTAL_TIME_LEFT,
                      m.KIOSK_PAUSE_TIMER_HINT_GAME_TIME, m.KIOSK_DAILY_ALLOWANCE_HINT_GAME_TIME,
                      m.KIOSK_START_TIMER_HINT_GAME_TIME, m.ADD_SAVED_TIME_TO_TIMER_GAME_TIME,
                      m.SCREEN_LOCKS_WHEN_GAME_TIME_ENDS):
            assert translations.gettext(label.source) != label.source or language == 'en', (language, label.source)
    assert {language for language in ids if language_direction(language) == 'rtl'} == {
        'ar', 'fa', 'he', 'ug', 'ur',
    }


def test_error_editor_prompt_has_two_nonempty_lines_in_every_language(production_catalogues):
    from common.oh_no_parent_control_ui import messages as m
    from common.oh_no_parent_control_ui.message import render

    for language, _name in SUPPORTED_LANGUAGES:
        translations = load_translations(language, localedir=production_catalogues)
        lines = render(m.ERROR_EDITOR_PLACEHOLDER, translations).splitlines()
        assert len(lines) == 2 and all(line.strip() for line in lines), language


def test_trusted_approval_prompt_has_distinct_localized_modes(production_catalogues):
    from common.oh_no_parent_control_ui import messages as m
    from common.oh_no_parent_control_ui.approval_prompt import format_approval_message

    for language, _name in SUPPORTED_LANGUAGES:
        translations = load_translations(language, localedir=production_catalogues)
        immediate = format_approval_message(300, True, translations)
        deferred = format_approval_message(300, True, translations, deferred=True)
        request, mode = deferred.rsplit('\n\n', 1)
        assert immediate.rsplit('\n\n', 1)[0] == request, language
        assert mode == m.POLKIT_APPROVE_LATER.render(translations), language
        assert mode != m.POLKIT_APPROVE_NOW.render(translations), language
        assert mode != m.POLKIT_APPROVE_LATER.source or language == 'en'
        assert '$(target-account)' in request, language


@pytest.mark.parametrize('language', [identity for identity, _name in SUPPORTED_LANGUAGES])
@pytest.mark.parametrize('surface', ['child', 'kiosk'])
def test_polkit_request_uses_child_catalogue_and_complete_prompt(
        production_catalogues, monkeypatch, language, surface):
    from oh_no_parent_control import core
    from tests.support.broker import Authorizer, Preferences, make_broker
    from common.oh_no_parent_control_ui import messages as m
    from common.oh_no_parent_control_ui.approval_prompt import format_requested_duration

    preferences = Preferences()
    preferences.values[1001]['parent_control_enabled'] = True
    preferences.update_language(1001, language)
    # Neither the kiosk, approver, nor another child's preference owns the prompt.
    for uid in (991, 1002, 1003):
        preferences.update_language(uid, 'de' if language == 'fr' else 'fr')
    loaded = []

    def load(saved):
        loaded.append(saved)
        return load_translations(saved, localedir=production_catalogues)

    monkeypatch.setattr(core, 'load_translations', load)
    authorizer = Authorizer('denied')
    broker = make_broker(authorizer=authorizer, preferences=preferences)
    translations = load_translations(language, localedir=production_catalogues)
    before_env, before_locale = os.environ.copy(), locale.setlocale(locale.LC_ALL)
    for seconds in (0, 6, 60, 3600, 3666, 7322, 86400):
        for allow_soft in (False, True):
            if surface == 'child':
                result = broker.request_own_access(1001, ':1.42', 1003, seconds, allow_soft)
            else:
                result = broker.request_access(991, ':1.42', 1001, 1003, seconds, allow_soft)
            assert result[1] == 'denied'
            kind, sender, _correlation, target, approver, message = authorizer.calls[-1]
            assert (kind, sender, target, approver) == (surface, ':1.42', 'Child', 'admin')
            duration = format_requested_duration(seconds, translations)
            # No soft-app time is left, so fixed minutes give one soft-app number.
            template = (m.POLKIT_GRANT if not allow_soft else m.POLKIT_GRANT_SOFT_APPS if not seconds
                        else m.POLKIT_GRANT_SOFT_APPS_FOR)
            expected = translations.gettext(template.source) % {
                'target': '$(target-account)', 'duration': duration,
            }
            paragraphs = message.split('\n\n')
            request = '\n\n'.join(paragraphs[:2])
            assert request == expected
            assert paragraphs[2:] == [translations.gettext(m.POLKIT_APPROVE_NOW.source)]
            lines = request.splitlines()
            assert len(lines) == 4, (language, message)
            assert lines[0].strip() and '$(target-account)' in lines[0], language
            assert duration in lines[1], language
            assert lines[2] == '', language
            assert lines[3].startswith('✓ ' if allow_soft else '✗ '), language
            if language == 'en':
                assert lines == [
                    'Grant access to $(target-account)',
                    f'for {duration}',
                    '',
                    ('✗ Soft-blocked not allowed' if not allow_soft
                     else '✓ Soft-blocked apps allowed' if not seconds
                     else f'✓ Soft-blocked apps allowed for {duration}'),
                ]
            else:
                assert not message.startswith('Grant '), language
            if seconds == 0:
                assert translations.gettext('Rest of the day') in message
    assert loaded == [language] * 14
    assert os.environ == before_env
    assert locale.setlocale(locale.LC_ALL) == before_locale


@pytest.mark.parametrize('seconds,allow_soft,left,soft_line', [
    (1800, True, 0, '✓ Soft-blocked apps allowed for 30 minutes'),
    # Soft-app time left counts to the nearest minute when the prompt opens.
    (1800, True, 14 * 60 + 37, '✓ Soft-blocked apps allowed for 30 minutes more, 45 minutes in total'),
    (1800, True, 29, '✓ Soft-blocked apps allowed for 30 minutes'),
    (6, True, 90, '✓ Soft-blocked apps allowed for 6 seconds more, 2 minutes, 6 seconds in total'),
    # Rest of the day allows soft apps until midnight, like the grant.
    (0, True, 600, '✓ Soft-blocked apps allowed'),
    # Without soft apps the soft-app time left stays, and the prompt says how long.
    (1800, False, 14 * 60 + 37,
     '✗ No added time for soft-blocked apps\n\nSoft-blocked apps stay allowed for the 15 minutes left.'),
    (0, False, 600, '✗ No added time for soft-blocked apps\n\nSoft-blocked apps stay allowed for the 10 minutes left.'),
    (1800, False, 0, '✗ Soft-blocked not allowed'),
    (1800, False, 29, '✗ Soft-blocked not allowed'),
])
def test_approval_prompt_shows_the_soft_app_time_that_results(
        production_catalogues, seconds, allow_soft, left, soft_line):
    from common.oh_no_parent_control_ui.approval_prompt import format_approval_message
    translations = load_translations('en', localedir=production_catalogues)
    message = format_approval_message(seconds, allow_soft, translations, soft_app_seconds_left=left)
    request = message.removesuffix('\n\nStart the approved time now.')
    assert request.split('\n\n', 1)[1] == soft_line


@pytest.mark.parametrize('language,seconds,expected', [
    ('de', 3666, '1 Stunde, 1 Minute, 6 Sekunden'),
    ('ru', 7322, '2 часа, 2 минуты, 2 секунды'),
    ('ru', 5 * 3600 + 5 * 60 + 5, '5 часов, 5 минут, 5 секунд'),
    ('en', 6, '6 seconds'),
    ('zz-future', 60, '1 minute'),
    ('', 0, 'Rest of the day'),
])
def test_polkit_duration_plural_wording_and_fallback(production_catalogues, language, seconds, expected):
    from common.oh_no_parent_control_ui.approval_prompt import format_requested_duration
    assert format_requested_duration(
        seconds, load_translations(language, localedir=production_catalogues)) == expected


@pytest.mark.parametrize('query,expected', [
    ('', {'pt', 'pt-BR', 'ru', 'sr-Latn'}),
    ('  gUÊS  ', {'pt', 'pt-BR'}),
    ('PORT*BR', {'pt-BR'}),
    ('Portuguese', {'pt', 'pt-BR'}),
    ('rUsSiAn', {'ru'}),
    ('Serbian', {'sr-Latn'}),
    ('РУСС', {'ru'}),
    ('sr-?atn', {'sr-Latn'}),
    ('[', set()),
    ('no such language', set()),
])
def test_language_search_matches_partial_native_names_and_ids(query, expected):
    choices = [('pt', 'Português'), ('pt-BR', 'Português (Brasil)'),
               ('ru', 'Русский'), ('sr-Latn', 'Srpski (latinica)')]
    assert {identity for identity, name in choices
            if language_matches(query, identity, name)} == expected


@pytest.mark.parametrize('query,expected', [
    ('Chinese', {'zh-Hans', 'zh-Hant'}),
    ('中文', {'zh-Hans', 'zh-Hant'}),
    ('  cHiN*SiMp  ', {'zh-Hans'}),
    ('Traditional', {'zh-Hant'}),
    ('Japanese', {'ja'}),
    ('German', {'de'}),
    ('Norwegian', {'nb', 'nn'}),
    ('Friulian', {'fur'}),
])
def test_language_search_matches_english_names(query, expected):
    assert {identity for identity, name in SUPPORTED_LANGUAGES
            if language_matches(query, identity, name)} == expected


def test_locale_resolution_matches_shell_and_preserves_distinct_variants():
    import json
    vectors = [(language, language) for language, _name in SUPPORTED_LANGUAGES]
    vectors += [
        ('pt_PT.UTF-8', 'pt'), ('pt_BR.UTF-8', 'pt-BR'), ('pt-AO', 'pt'),
        ('zh_TW.UTF-8', 'zh-Hant'), ('zh_HK', 'zh-Hant'), ('zh-MO', 'zh-Hant'),
        ('zh_CN', 'zh-Hans'), ('zh-SG', 'zh-Hans'), ('zh', 'zh-Hans'),
        ('zh-Hans-TW', 'zh-Hans'), ('zh-Hant-CN', 'zh-Hant'),
        ('sr_RS.UTF-8@latin', 'sr-Latn'), ('sr@latin', 'sr-Latn'),
        ('sr-Latn-RS', 'sr-Latn'), ('sr-Cyrl-RS', 'sr'), ('sh', 'sr-Latn'),
        ('nb_NO', 'nb'), ('nn_NO', 'nn'), ('no_NO', 'nb'),
        ('iw_IL', 'he'), ('in_ID', 'id'), ('ar_EG', 'ar'), ('nl_NL', 'nl'),
        ('en_GB', 'en'), ('fr-CA', 'fr'), ('DE_de', 'de'),
        ('zz-future', 'en'), ('../../fr', 'en'), ('C.UTF-8', 'en'), ('', 'en'),
    ]
    for locale_name, expected in vectors:
        assert supported_language(locale_name) == expected, locale_name
    script = '''
import {readFileSync} from 'node:fs';
import {supportedLanguage} from './child/languages.mjs';
const languages = JSON.parse(readFileSync('common/oh_no_parent_control_ui/languages.json', 'utf8'));
const locales = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(locales.map(locale => supportedLanguage(locale, languages))));
'''
    result = subprocess.run(['node', '--input-type=module', '-e', script], cwd=ROOT,
                            input=json.dumps([locale for locale, _expected in vectors]),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [expected for _locale, expected in vectors]


def test_all_shipped_messages_preserve_operands_and_python_shell_plural_parity(production_catalogues):
    import ast
    import json
    import re
    # Use the POT rather than only the exported Shell dictionary: production
    # call sites also have contextual and inline messages outside that export.
    messages = []
    for block in (ROOT / 'po/oh-no-parent-control.pot').read_text(encoding='utf-8').split('\n\n'):
        fields, active = {}, None
        for line in block.splitlines():
            match = re.match(r'^(msgctxt|msgid|msgid_plural) (".*")$', line)
            if match:
                active = match[1]
                fields[active] = ast.literal_eval(match[2])
            elif line.startswith('"') and active:
                fields[active] += ast.literal_eval(line)
            elif not line.startswith('#'):
                active = None
        if fields.get('msgid'):
            messages.append((fields.get('msgctxt'), [fields['msgid']] +
                             ([fields['msgid_plural']] if 'msgid_plural' in fields else [])))
    placeholder = re.compile(r'%\(([^)]+)\)([sdg])')
    lookups, expected = [], []
    for language, _name in SUPPORTED_LANGUAGES:
        if language == 'en':
            continue
        translations = load_translations(language, localedir=production_catalogues)
        path = production_catalogues / language.replace('-', '_') / 'LC_MESSAGES' / (DOMAIN + '.mo')
        for context, forms in messages:
            key = (context, forms[0])
            # Cover every residue in the catalogue's integer plural rules,
            # including Arabic's six forms and Slavic teen/hundred boundaries.
            counts = (*range(201), 1000, 1000000) if len(forms) == 2 else (1,)
            indexes = set()
            for count in counts:
                # Missing entries must not silently pass via source fallback.
                source_key = context + '\x04' + forms[0] if context else forms[0]
                catalog_key = (source_key, translations.plural(count)) if len(forms) == 2 else source_key
                if len(forms) == 2:
                    indexes.add(translations.plural(count))
                assert translations._catalog.get(catalog_key), (language, key, count)
                translated = (translations.npgettext(context, *forms, count) if context and len(forms) == 2
                              else translations.pgettext(context, forms[0]) if context
                              else translations.ngettext(*forms, count) if len(forms) == 2
                              else translations.gettext(forms[0]))
                assert sorted(placeholder.findall(translated)) == sorted(placeholder.findall(forms[0])), (language, key)
                assert re.findall(r'</?[A-Za-z][^>]*>|&(?:[A-Za-z]+|#[0-9]+);', translated) == re.findall(
                    r'</?[A-Za-z][^>]*>|&(?:[A-Za-z]+|#[0-9]+);', forms[0]), (language, key, 'markup')
                if 'Oh No! Parent Control' in forms[0]:
                    assert 'Oh No! Parent Control' in translated, (language, key, 'branding')
                if forms[0] == 'Enter a requested duration from 0.1 through 1440 minutes.':
                    # UI language does not change the accepted ASCII decimal
                    # syntax or bounds. A localized comma would mislead users.
                    assert '0.1' in translated and '1440' in translated, (language, key, 'numeric input')
                values = {name: 'Zoë <&>' if kind == 's' else count
                          for name, kind in placeholder.findall(forms[0])}
                assert isinstance(translated % values, str), (language, key)
                lookups.append([str(path), forms, count, context])
                expected.append(translated)
            if len(forms) == 2:
                nplurals = int(re.search(r'nplurals\s*=\s*(\d+)', translations.info()['plural-forms'])[1])
                assert indexes == set(range(nplurals)), (language, key, indexes)
    script = '''
import {readFileSync} from 'node:fs';
import {Catalogue} from './child/gettext.mjs';
const cache = new Map();
const results = JSON.parse(readFileSync(0, 'utf8')).map(([path, forms, n, context]) => {
    if (!cache.has(path)) cache.set(path, new Catalogue(readFileSync(path)));
    const catalogue = cache.get(path);
    return context && forms.length === 2 ? catalogue.npgettext(context, ...forms, n)
        : context ? catalogue.pgettext(context, forms[0])
        : forms.length === 2 ? catalogue.ngettext(...forms, n) : catalogue.gettext(forms[0]);
});
process.stdout.write(JSON.stringify(results));
'''
    result = subprocess.run(['node', '--input-type=module', '-e', script], cwd=ROOT,
                            input=json.dumps(lookups), capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected
    # Run the same real MO vectors in the product's JavaScript runtime too.
    vectors = production_catalogues / 'lookups.json'
    vectors.write_text(json.dumps(lookups), encoding='utf-8')
    gjs_script = production_catalogues / 'parity.mjs'
    gjs_script.write_text('''
import Gio from 'gi://Gio';
import {Catalogue} from %s;
const read = path => Gio.File.new_for_path(path).load_contents(null)[1];
const cache = new Map();
const results = JSON.parse(new TextDecoder().decode(read(ARGV[0]))).map(([path, forms, n, context]) => {
    if (!cache.has(path)) cache.set(path, new Catalogue(read(path)));
    const catalogue = cache.get(path);
    return context && forms.length === 2 ? catalogue.npgettext(context, ...forms, n)
        : context ? catalogue.pgettext(context, forms[0])
        : forms.length === 2 ? catalogue.ngettext(...forms, n) : catalogue.gettext(forms[0]);
});
print(JSON.stringify(results));
''' % json.dumps((ROOT / 'child/gettext.mjs').as_uri()), encoding='utf-8')
    result = subprocess.run(['gjs', '-m', str(gjs_script), str(vectors)], cwd=ROOT,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected


@pytest.mark.parametrize('language,unit', [
    ('ru', 'часа'), ('pl', 'godziny'), ('en', 'hours'), ('de', 'Stunden'),
    ('es', 'horas'), ('it', 'ore'), ('ja', '時間'), ('zh-Hans', '小时'),
])
@pytest.mark.parametrize('count', [0.5, 1.5, 2.5, 5.5, 21.5])
def test_fractional_hours_use_native_wording(production_catalogues, language, unit, count):
    from common.oh_no_parent_control_ui.messages import hour_count
    assert hour_count(count).render(load_translations(language, localedir=production_catalogues)) == f'{count} {unit}'


@pytest.mark.parametrize('language,singular,plural', [('fr', 'heure', 'heures'), ('pt-BR', 'hora', 'horas')])
@pytest.mark.parametrize('count', [0.5, 1.5, 2.5, 5.5, 21.5])
def test_fractional_hours_below_two_retain_singular(
        production_catalogues, language, singular, plural, count):
    from common.oh_no_parent_control_ui.messages import hour_count
    translations = load_translations(language, localedir=production_catalogues)
    assert hour_count(count).render(translations) == f'{count} {singular if count < 2 else plural}'


def test_deferred_context_survives_named_formatting_and_english_fallback(catalogues):
    from common.oh_no_parent_control_ui.message import pgettext
    message = pgettext('verb', 'Open')
    assert message.render(load_translations('fr', localedir=catalogues)) == 'Ouvrir'
    formatted = pgettext('fractional hours below two', '%(count)g hours') % {'count': 1.5}
    assert formatted.context == 'fractional hours below two'
    assert formatted.render(gettext.NullTranslations()) == '1.5 hours'


@pytest.mark.parametrize('language,expected', [
    ('ru', ['0 часов', '1 час', '2 часа', '5 часов', '21 час']),
    ('pl', ['0 godzin', '1 godzina', '2 godziny', '5 godzin', '21 godzin']),
])
def test_integer_hours_retain_catalogue_plurals(production_catalogues, language, expected):
    from common.oh_no_parent_control_ui.messages import hour_count
    translations = load_translations(language, localedir=production_catalogues)
    assert [hour_count(count).render(translations) for count in (0, 1, 2, 5, 21)] == expected


@pytest.mark.parametrize('language,heading,categories', [
    ('de', 'Ein Fehler ist aufgetreten', 'Fehlerkategorien'),
    ('ru', 'Произошла ошибка', 'Категории ошибок'),
    ('pl', 'Wystąpił błąd', 'Kategorie błędów'),
])
def test_error_explanations_render_in_destination_language(
        production_catalogues, language, heading, categories):
    from common.oh_no_parent_control_ui.errors import ErrorReport
    from common.oh_no_parent_control_ui.message import render
    report = ErrorReport.capture('Parent App', RuntimeError('private-content'))
    text = render(report.message, load_translations(language, localedir=production_catalogues))
    assert text.startswith(heading + '\n')
    assert categories + ': RuntimeError' in text
    assert 'The operation could not be completed' not in text
    assert 'private-content' not in text


@pytest.mark.parametrize('language,units', [('fr', ('Ko', 'Mo')), ('ru', ('КБ', 'МБ'))])
def test_attachment_sizes_use_localized_units(production_catalogues, language, units):
    from common.oh_no_parent_control_ui.feedback import FeedbackDialog
    from common.oh_no_parent_control_ui.message import render
    translations = load_translations(language, localedir=production_catalogues)
    assert render(FeedbackDialog._format_size(1536), translations) == '1.5 ' + units[0]
    assert render(FeedbackDialog._format_size(1572864), translations) == '1.5 ' + units[1]
    assert render(FeedbackDialog._format_size(1023), translations) == translations.ngettext(
        '%(count)d byte', '%(count)d bytes', 1023) % {'count': 1023}
