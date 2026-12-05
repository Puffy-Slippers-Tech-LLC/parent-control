"""Shared English presentation strings. Edit here, then run make update-pot.

Never put account names, application names, filenames or protocol values here.
Named operands remain data; all frontends use the same gettext domain.
"""

from .message import gettext, ngettext, pgettext

# Translators: Short row label for the remaining daily allowance.
DAILY_ALLOWANCE_LEFT = gettext('Daily allowance left')
# Translators: Short row label for the remaining time from a one-time grant.
ONE_TIME_GRANT_LEFT = gettext('One-time grant left')
# Translators: Short row label for daily and extra time added together.
TOTAL_TIME_LEFT = gettext('Total time left')
ALWAYS_ALLOWED = gettext('Always Allowed')
HARD_BLOCKED = gettext('Hard Blocked')
SOFT_BLOCKED = gettext('Soft Blocked')
PATTERN_MATCH = gettext('Pattern Match')
MATCHES_VERSIONED_FILENAMES_USING_A_WILDCARD = gettext('Matches versioned filenames using a wildcard.')
PRECISE_EXECUTION_PATH = gettext('Precise execution path')
MATCHES_ONLY_THIS_EXACT_EXECUTABLE_PATH = gettext('Matches only this exact executable path.')
SOME_APP_LIMITS_COULD_NOT_BE_APPLIED_AFFECTED_APPS_OR_UPDATED_VE = gettext('Some app limits could not be applied. Affected apps or updated versions may be unrestricted. Other controls remain available, and saved rules will be retried automatically.')
SELECTED_CHILD_LABEL_S = gettext('Selected child: %(label)s.')
NO_CHILD_ACCOUNT_IS_SELECTED = gettext('No child account is selected.')
SELECTED_CHILD = gettext('Selected child')
ONLY_NON_ADMIN_ACCOUNTS_CAN_BE_MANAGED = gettext('Only non-admin accounts can be managed.')
PARENT_APP_MENU = gettext('Parent app menu')
OPEN_PREFERENCES_HELP_AND_PRODUCT_INFORMATION = gettext('Open preferences, help and product information.')
FEEDBACK = gettext('Feedback')
SEND_FEEDBACK_ABOUT_THE_APP = gettext('Send feedback about the app.')
CHOOSE_THE_CHILD_WHOSE_SCREEN_TIME_AND_APP_POLICY_ARE_DISPLAYED = gettext('Choose the child whose screen time and app policy are displayed.')
REVOKE_ONE_TIME_ACCESS = gettext('Revoke one-time access')
REMOVE_THE_SELECTED_CHILD_S_ACTIVE_ONE_TIME_GRANT_AFTER_CONFIRMA = gettext("Remove the selected child's active one-time grant after confirmation.")
SCREEN_LIMITS = gettext('Screen Limits')
SCREEN_TIME_LIMIT = gettext('Screen time limit')
ENABLE_OR_DISABLE_DAILY_SCREEN_TIME_CONTROL_FOR_THE_SELECTED_CHI = gettext('Enable or disable daily screen-time control for the selected child.')
DAILY_TIME_ALLOWANCE = gettext('Daily time allowance')
CHOOSE_THE_SELECTED_CHILD_S_DAILY_SCREEN_TIME_ALLOWANCE = gettext("Choose the selected child's daily screen-time allowance.")
CUSTOM_DAILY_ALLOWANCE = gettext('Custom daily allowance')
ENTER_A_WHOLE_NUMBER_OF_MINUTES_FROM_ZERO_THROUGH_1439 = gettext('Enter a whole number of minutes from zero through 1439.')
TODAY_S_REMAINING_TIME = gettext("Today's remaining time")
EXPAND_OR_COLLAPSE_THE_DAILY_AND_ONE_TIME_REMAINING_TIME_CALCULA = gettext('Expand or collapse the daily and one-time remaining-time calculation.')
APP_LIMITS = gettext('App Limits')
SEARCH_INSTALLED_APPS = gettext('Search installed apps')
SEARCH_LANGUAGES = gettext('Search languages')
FILTER_THE_SELECTED_CHILD_S_AVAILABLE_APPLICATIONS = gettext("Filter the selected child's available applications.")
APP_NAME_AMP_DETAIL = gettext('App Name &amp; Detail')
HIDE_REMAINING_TIME_CALCULATION = gettext('Hide remaining-time calculation')
COLLAPSE_THE_REMAINING_TIME_CALCULATION_DETAILS = gettext('Collapse the remaining-time calculation details.')
FILTER_LABEL_S = gettext('Filter %(label)s')
POLICY_LEGEND = gettext('Policy legend')
EXPAND_OR_COLLAPSE_THE_APP_ACCESS_AND_MATCH_RULE_LEGEND = gettext('Expand or collapse the app access and match-rule legend.')
APP_NAME_S_MATCH_RULE = gettext('%(app_name)s match rule')
CHOOSE_WHETHER_THIS_APPLICATION_S_SAVED_RULE_MATCHES_AN_EXACT_PA = gettext("Choose whether this application's saved rule matches an exact path or versioned filename pattern.")
THE_PARENT_APP_COULD_NOT_LOAD_PLEASE_TRY_AGAIN_LATER = gettext('The Parent App could not load. Please try again later.')
REVOKES_ONE_TIME_SCREEN_TIME_AND_APP_ACCESS_GRANTS_GRANTED_TO_CH = gettext('Revokes one-time screen time and app access grants granted to %(child_name)s.')
LOADING = gettext('Loading…')
RESTART_REQUIRED = gettext('Restart required')
REBOOT_NOW = gettext('Reboot now')
RESTART_FOR_PROPER_OPERATION = gettext('Restart the computer for Oh No! Parent Control to work properly.')
INSTALLED_APPS_COULD_NOT_BE_LOADED_PLEASE_TRY_AGAIN_LATER = gettext('Installed apps could not be loaded. Please try again later.')
UNAVAILABLE = gettext('Unavailable')
REMAINING_TIME_COULD_NOT_BE_LOADED_PLEASE_TRY_AGAIN_LATER = gettext('Remaining time could not be loaded. Please try again later.')
DETAIL_S_AFFECTED_APPS_APPS_S = gettext('%(detail)s\nAffected apps: %(apps)s')
APP_LIMIT_STATUS_IS_UNAVAILABLE_RETRYING_AUTOMATICALLY = gettext('App limit status is unavailable. Retrying automatically.')
CANCEL = gettext('Cancel')
REVOKE_GRANT = gettext('Revoke grant')
ONE_TIME_GRANT_REVOKED = gettext('One-time grant revoked')
CUSTOM_AMOUNT = gettext('Custom amount…')
CUSTOM_AMOUNT_2 = gettext('Custom amount')
ENTER_A_CUSTOM_DAILY_ALLOWANCE_IN_MINUTES = gettext('Enter a custom daily allowance in minutes.')
ENTER_A_WHOLE_NUMBER_FROM_0_TO_1439 = gettext('Enter a whole number from 0 to 1439.')
ROW_APP_NAME_S_MATCH_RULE = gettext('%(row_app_name)s match rule')
CURRENT_MATCH_RULE_RULE_S = gettext('Current match rule: %(rule)s')
RESET_TO_DEFAULT = gettext('Reset to Default')
SAVE = gettext('Save')
APPLICATION_MATCH_RULE = gettext('Application match rule')
ENTER_AN_EXACT_EXECUTION_PATH_OR_A_VERSIONED_FILENAME_PATTERN = gettext('Enter an exact execution path or a versioned filename pattern.')
COULD_NOT_SAVE_SETTING_S_PLEASE_TRY_AGAIN_LATER = gettext('Could not save %(setting)s. Please try again later.')
CHILD_ACCOUNT_LABEL_S = gettext('Child account: %(label)s')
MANAGE_SCREEN_TIME_AND_APP_POLICY_FOR_LABEL_S = gettext('Manage screen time and app policy for %(label)s.')
APP_NAME_S_LOGO = gettext('%(app_name)s logo')
PREFERENCES = gettext('Preferences')
HELP = gettext('Help')
ABOUT = gettext('About')
MENU = gettext('Menu')
CHILD_ACCOUNT = gettext('Child account')
REVOKES_ONE_TIME_SCREEN_TIME_AND_APP_ACCESS_GRANTS = gettext('Revokes one-time screen time and app access grants.')
NO_INTERACTIVE_NON_ADMINISTRATOR_ACCOUNT_WAS_FOUND = gettext('No interactive non-administrator account was found.')
SHOW_THE_LABEL_S_PAGE = gettext('Show the %(label)s page.')
SCREEN_TIME_LIMIT_2 = gettext('Screen Time Limit')
TURN_ON_OFF_SCREEN_TIME_LIMIT = gettext('Turn on / off screen time limit')
DAILY_TIME_ALLOWANCE_2 = gettext('Daily Time Allowance')
TODAY_S_REMAINING_TIME_2 = gettext("Today's Remaining Time")
TIME_LEFT_FOR_TODAY = gettext('Time left for today')
MATCH_RULE = gettext('Match Rule')
ACCESS_RULE = gettext('Access Rule')
HIDE_CALCULATION = gettext('Hide calculation')
FILTER_BY_LABEL_S = gettext('Filter by %(label)s')
QUICK_REFERENCE_FOR_ACCESS_AND_MATCH_RULES = gettext('Quick reference for access and match rules')
SHOW_LEGEND = gettext('Show legend')
APP_ACCESS_WHAT_HAPPENS = gettext('App Access (What happens)')
MATCH_RULE_HOW_APPS_ARE_MATCHED = gettext('Match Rule (How apps are matched)')
UNDERSTANDING_ACCESS_RULES_AND_MATCH_RULES = gettext('Understanding access rules and match rules')
HIDE_LEGEND = gettext('Hide legend')
YOUR_LANGUAGE_PREFERENCE_COULD_NOT_BE_LOADED_OPEN_PREFERENCES_TO = gettext('Your language preference could not be loaded. Open Preferences to try again.')
EDIT_MATCH_RULE = gettext('Edit match rule')
APP_NAME_S_ACCESS_RULE_STATE_LABEL_S = gettext('%(app_name)s access rule: %(state_label)s')
SET_THE_SELECTED_CHILD_S_ACCESS_RULE_FOR_APP_NAME_S_TO_STATE_LAB = gettext("Set the selected child's access rule for %(app_name)s to %(state_label)s.")
APP_LIMIT_STATUS_COULD_NOT_BE_CHECKED_OTHER_CONTROLS_REMAIN_AVAI = gettext('App limit status could not be checked. Other controls remain available.')
REVOKE_ONE_TIME_GRANT = gettext('Revoke one-time grant?')
THESE_RUNNING_SOFT_BLOCKED_APPS_WILL_BE_CLOSED = gettext('These running soft blocked apps will be closed:')
THIS_WILL_REVOKE_ONE_TIME_SCREEN_TIME_AND_ACCESS_TO_SOFT_BLOCKED = gettext('This will revoke one-time screen time and access to soft blocked apps granted to %(child_name)s, close their running blocked apps, and lock their desktop when no time remains. Their remaining daily time allowance is not impacted.')
KEEP_THE_CURRENT_ONE_TIME_GRANT = gettext('Keep the current one-time grant.')
REVOKE_THE_SELECTED_CHILD_S_ONE_TIME_GRANT = gettext("Revoke the selected child's one-time grant.")
SET_THE_SELECTED_CHILD_S_DAILY_ALLOWANCE_TO_DAILY_LIMIT_LABEL_MI = gettext("Set the selected child's daily allowance to %(daily_limit_label_minutes)s.")
CUSTOM_VALUE = gettext('Custom value')
EDIT_MATCH_RULE_2 = gettext('Edit Match Rule')
CLOSE = gettext('Close')
WHATS_NEW = gettext("What's New")
WHATS_NEW_VERSION = gettext("What's New in v%(version)s")
WHATS_NEW_MENU_HINT = gettext('You can open this again from the app menu.')
WHATS_NEW_CHILD_SUBTITLE = gettext('Here’s what’s new for you. Updates for parents aren’t shown here.')
SEE_MORE = gettext('See More')
CLOSE_THE_ADMINISTRATOR_REQUIRED_NOTICE = gettext('Close the administrator-required notice.')
NONE = gettext('(None)')
REVOKE_ONE_TIME_GRANT_2 = gettext('Revoke one-time grant')
REVOKE = gettext('Revoke')
MINUTES = gettext('minutes')
INSTALLED_APPS = gettext('Installed apps')
DESKTOP_APPIMAGE_FLATPAK_SNAP_AND_SYSTEM_LAUNCHERS = gettext('Desktop, AppImage, Flatpak, Snap, and system launchers')
ICON = gettext('Icon')
LOADING_INSTALLED_APPS = gettext('Loading installed apps for %(child_name)s...')
HOW_IT_S_CALCULATED = gettext("How it's calculated")
LEGEND = gettext('Legend')
APP_CAN_ALWAYS_BE_USED = gettext('App can always be used')
APP_IS_COMPLETELY_BLOCKED_AND_CAN_ONLY_BE_ALLOWED_BY_ADMINS = gettext('App is completely blocked and can only be allowed by admins')
APP_IS_BLOCKED_AND_CAN_BE_GRANTED_ONE_TIME_EXTENSION_PER_CHILD_R = gettext('App is blocked and can be granted one-time extension per child request if time limit is enabled')
MATCHES_BY_PATTERN_TO_COVER_EXEC_PATH_WITH_CHANGING_VERSION_NUMB = gettext('Matches by pattern\n to cover exec path with changing version numbers (e.g., Lunar Client-*-ow_*.AppImage)')
MATCHES_EXACT_APP_PATH_E_G_USR_BIN_FIREFOX = gettext('Matches exact app path\n(e.g., /usr/bin/firefox)')
CHILD_ACCOUNTS_COULD_NOT_BE_REFRESHED_RETRYING_AUTOMATICALLY = gettext('Child accounts could not be refreshed. Retrying automatically.')
NO_INTERACTIVE_NON_ADMIN_USERS_WERE_FOUND = gettext('No interactive non-admin users were found')
INVALID_DAILY_ALLOWANCE_ENTER_A_WHOLE_NUMBER_FROM_0_TO_1439 = gettext('Invalid daily allowance. Enter a whole number from 0 to 1439.')
USE_AN_EXACT_EXECUTION_PATH_OR_INCLUDE_FOR_A_VERSIONED_FILENAME = gettext('Use an exact execution path, or include * for a versioned filename pattern.')
ADMINISTRATOR_ACCESS_REQUIRED = gettext('Administrator access required')
ADMINISTRATOR_REQUIRED = gettext('Administrator Required')
ONLY_AN_ADMINISTRATOR_CAN_MANAGE_PARENTAL_CONTROLS_SIGN_IN_WITH = gettext('Only an administrator can manage parental controls.\nSign in with an administrator account to open the Parent App.')
ONLY_AN_ADMINISTRATOR_CAN_MANAGE_PARENTAL_CONTROLS_SIGN_IN_WITH_2 = gettext('Only an administrator can manage parental controls. Sign in with an administrator account to open the Parent App.')
ANOTHER_APPLICATION = gettext('another application')
A_MATCH_RULE_IS_REQUIRED = gettext('A match rule is required')
A_PRECISE_MATCH_MUST_BE_THIS_APP_S_EXECUTION_PATH = gettext("A precise match must be this app's execution path")
CONTINUE = gettext('Continue')
SAVE_YOUR_LANGUAGE_PREFERENCE = gettext('Save your language preference.')
YOUR_LANGUAGE_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN = gettext('Your language could not be saved. Please try again.')
LANGUAGE = gettext('Language')
CHOOSE_YOUR_LANGUAGE = gettext('Choose your language')
# Translators: The name operand is the child's display name, with escaped styling markup.
LANGUAGE_FOR_NAME = gettext('For %(name)s')
YOU_CAN_CHANGE_IT_IN_PREFERENCES = gettext('You can change it in preferences')
SELECT_NAME_S = gettext('Select %(name)s.')
TIME_GRANTED = gettext('Time granted')
TIME_GRANTED_CLOSE = gettext('Time granted, Close')
ESTIMATED_REMAINING_TIME_FORMAT_DURATION_SECONDS_S = gettext('Estimated remaining time: %(format_duration_seconds)s')
# Translators: Tab for requesting screen time, next to the Approved time tab.
REQUEST_TIME = gettext('Request time')
REQUEST_MORE_TIME = gettext('Request more time')
APPROVED_TIME = gettext('Approved time')
REQUEST_USE_NOW = gettext('Request & use now')
MORE_REQUEST_OPTIONS = gettext('More request options')
REQUEST_USE_LATER = gettext('Request & Use Later')
REST_OF_DAY_CANNOT_BE_SAVED = gettext("Rest of the day can't be saved as it won't give you any extra time today.")
TIMER_PAUSED = gettext('Timer paused')
CHILD_CAN_START_SAVED_TIME_LATER = gettext('The child can start this time later.')
CLEARS_SAVED_TIME = gettext('This also clears saved time.')
USE_SAVED_TIME = gettext('Use saved time')
USE_ALLOWANCE = gettext('USE ALLOWANCE')
SIGN_IN_NOW = gettext('SIGN IN NOW')
KIOSK_START_TIMER_HINT = gettext('Click the big green button to start your timer. Then you can sign in again!')
# Translators: Approved time hint, read by children, while game time is saved.
# The big green button starts the timer. Keep it short and friendly.
KIOSK_START_TIMER_HINT_GAME_TIME = gettext(
    'Click the big green button to start your timer, then sign in. Your screen will lock when game time ends.')
KIOSK_DAILY_ALLOWANCE_HINT = gettext(
    'You still have daily allowance left. Just sign in, and your timer will start automatically.')
# Translators: Approved time hint, read by children, while game time is saved
# and daily allowance is left. Keep it short and friendly.
KIOSK_DAILY_ALLOWANCE_HINT_GAME_TIME = gettext(
    'Just sign in to start your timer and game time. Your screen will lock when game time ends.')
# Translators: Approved time heading for children, followed by the Timer
# running or Timer paused capsule.
REMAINING_TIME = gettext('Remaining time')
TIMER_RUNNING = gettext('Timer running')
SOFT_BLOCKED_APPS_NOT_ALLOWED = gettext('Soft blocked apps not allowed')
# Translators: Approved time capsule while game time is left. time is a compact
# duration such as "24m" or "1h 5m 30s" that counts down.
SOFT_BLOCKED_APPS_ALLOWED_FOR = gettext('Soft blocked apps allowed for %(time)s')
# Translators: Approved time hint, read by children, while a game is still open
# behind the lock after its game time ended. Keep it short and friendly.
GAME_STILL_OPEN_HINT = gettext(
    'Your game is still open. Ask for more game time to keep playing. If you sign in now, it will close.')
PAUSE_TIMER = gettext('Pause timer')
PAUSE_TIMER_FIRST = gettext('Pause your timer first')
PAUSE_TIMER_FIRST_BODY = gettext(
    'Your timer is still running. If you want to ask for more time and use it later, please pause your timer first.')
SAVE_REMAINING_TIME_FOR_LATER = gettext('Save the remaining time for later.')
KIOSK_PAUSE_TIMER_HINT = gettext('Click the big green button to pause your timer. You can use the rest of your time later!')
# Translators: Approved time hint, read by children, while game time runs. The
# big green button pauses the timer. Keep it short and friendly.
KIOSK_PAUSE_TIMER_HINT_GAME_TIME = gettext(
    'Your screen will lock when game time ends. Click the big green button to save the rest for later!')
# Translators: Approved time hint, read by children, under "Approved until
# 23:59" while game time runs. Keep it short and friendly.
SCREEN_LOCKS_WHEN_GAME_TIME_ENDS = gettext('Your screen will lock when game time ends.')
# Translators: duration is a localized amount of remaining screen time.
TODAYS_DAILY_TIME = gettext("Today's daily time: %(duration)s")
# Translators: Static hint in the Approved time footer, read by children. Keep it short and friendly.
APPROVED_TIME_FOOTER_HINT = gettext('Check, pause or resume your time.')
PAUSE_AND_LOCK_QUESTION = gettext('Pause and lock the screen?')
# Translators: duration is the estimated total saved screen time after this action.
LOCK_CONFIRMATION_BODY = gettext('About %(duration)s will be saved. Your screen will lock now and you’ll need your password to return. Before you return, start your saved time at the request station.')
PAUSE_AND_LOCK = gettext('PAUSE & LOCK')
SIGN_OUT_AND_PAUSE = gettext('SIGN OUT & PAUSE')
PAUSE_ALLOWANCE_CONFIRMATION = gettext(
    "You'll be signed out and your timer will pause. Anything you haven't saved will be lost. "
    "To keep it, choose Cancel, go back to your desktop and save your work before signing out.")
NO_APPROVED_TIME = gettext('No approved time available')
# Translators: time is a local clock time, for example 21:30.
APPROVED_UNTIL = gettext('Approved until %(time)s')
APPROVED_UNTIL_MIDNIGHT = gettext('Approved until midnight')
PLAY_UNTIL_MIDNIGHT = gettext('You can already use the computer until midnight.')
DEADLINE_PAUSE_MIDNIGHT = gettext(
    "Take a break whenever you like. You can come back at any time until midnight. "
    "Asking for more time or pausing your timer won't give you any extra time today.")
# Translators: time is the local clock time when playtime ends, for example 21:30.
PLAY_UNTIL_TIME = gettext('You can play until %(time)s')
DEADLINE_PAUSE_TIME = gettext('Take a break whenever you like. You can come back and play before %(time)s. Pausing won’t make playtime last longer.')
GOT_IT = gettext('Got it')
ADD_SAVED_TIME_TO_TIMER = gettext('Add saved time to the timer')
# Translators: Approved time hint, read by children, while game time is saved.
# Keep it short and friendly.
ADD_SAVED_TIME_TO_TIMER_GAME_TIME = gettext(
    'Add saved time to the timer. Your screen will lock when game time ends.')
LOADING_TIME_STATUS = gettext('Loading time status…')
TIME_STATUS_UNAVAILABLE = gettext('Time status unavailable')
TIME_CONTROLS_BUSY = gettext('Time controls are busy. Try again.')
UPDATING_APPROVED_TIME = gettext('Updating approved time…')
PAUSING_TIMER = gettext('Pausing timer…')
STARTING_TIMER = gettext('Starting timer…')
TIME_STATUS_CHANGED = gettext('The time status changed. Try again.')
TIMER_COULD_NOT_BE_PAUSED = gettext('The timer could not be paused.')
# Translators: name is the selected child's display name.
CHILD_IS_USING_DESKTOP = gettext('%(name)s is using the desktop.')
# Translators: duration is a localized amount of saved screen time.
SAVED_IF_APPROVED = gettext('Saved if approved: %(duration)s')
ALREADY_SAVED = gettext('Already saved: %(duration)s')
REVIEW_ERROR_REPORT_BEFORE_EXIT = gettext('Review an error report before closing or returning to the sign-in screen.')
PREFERENCES_2 = gettext('PREFERENCES')
CHOOSE_YOUR_LANGUAGE_2 = gettext('Choose your language.')
ABOUT_2 = gettext('ABOUT')
SHOW_PRODUCT_NAME_VERSION_AND_LEGAL_INFORMATION = gettext('Show product name, version, and legal information.')
MUTE_REQUEST_SCREEN_SOUND = gettext('Mute request-screen sound')
TURN_LIGHTNING_AND_ITS_THUNDER_SOUND_ON_OR_OFF = gettext('Turn lightning and its thunder sound on or off.')
REQUEST_SCREEN_MENU = gettext('Request-screen menu')
OPEN_PREFERENCES_HELP_AND_PRODUCT_INFORMATION_FOR_THIS_REQUEST_S = gettext('Open preferences, help and product information for this request screen.')
RETURN_TO_SIGN_IN = gettext('Return to Sign-In')
CLOSE_THE_RESULT_SCREEN_OR_RETURN_TO_THE_SIGN_IN_SCREEN = gettext('Close the result screen or return to the sign-in screen.')
REPORT_THIS_ERROR = gettext('Report this error')
CALCULATING_TIME_ESTIMATE = gettext('Calculating time estimate…')
HELP_2 = gettext('HELP')
OPEN_THE_PRODUCT_WEBSITE_IN_THE_BROWSER = gettext('Open the product website in the browser.')
MUTE_SOUND_AND_LIGHTNING = gettext('Mute sound and lightning')
UNMUTE_SOUND_AND_LIGHTNING = gettext('Unmute sound and lightning')
UNMUTE_REQUEST_SCREEN_SOUND = gettext('Unmute request-screen sound')
IF_APPROVED_ACCESS_UNTIL_MIDNIGHT = gettext('If approved, access until midnight.')
TIME_ESTIMATE_UNAVAILABLE = gettext('Time estimate unavailable')
THE_ESTIMATED_REMAINING_TIME_COULD_NOT_BE_LOADED = gettext('The estimated remaining time could not be loaded.')
SETTINGS_COULD_NOT_BE_SAVED = gettext('Settings could not be saved')
YOUR_REQUEST_CHOICES_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN_LATER = gettext('Your request choices could not be saved. Please try again later.')
YOUR_SOUND_PREFERENCE_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN_LATER = gettext('Your sound preference could not be saved. Please try again later.')
YOUR_REQUEST_PREFERENCES_COULD_NOT_BE_SAVED_PLEASE_TRY_AGAIN_LAT = gettext('Your request preferences could not be saved. Please try again later.')
REQUEST_APPROVED = gettext('Request approved')
REQUEST_DENIED = gettext('Request denied')
CHILD = gettext('Child')
APPROVING_PARENT = gettext('Approving parent')
APPROVER = gettext('Approver')
CUSTOM_DURATION_IN_MINUTES = gettext('Custom duration in minutes')
ENTER_A_REQUESTED_DURATION_FROM_0_1_THROUGH_1440_MINUTES = gettext('Enter a requested duration from 0.1 through 1440 minutes.')
ALLOW_SOFT_BLOCKED_APPS = gettext('Allow soft blocked apps')
CHOOSE_WHETHER_THIS_REQUEST_TEMPORARILY_ALLOWS_SOFT_BLOCKED_APPS = gettext('Choose whether this request temporarily allows soft blocked apps.')
REQUEST_ACCESS = gettext('Request access')
SUBMIT_THE_SELECTED_DURATION_AND_APP_ACCESS_CHOICE_FOR_APPROVAL = gettext('Submit the selected duration and app access choice for approval.')
CANCEL_REQUEST = gettext('Cancel request')
CLOSE_THIS_REQUEST_SCREEN_WITHOUT_REQUESTING_ADDITIONAL_TIME = gettext('Close this request screen without requesting additional time.')
LOADING_ACCOUNTS = gettext('Loading accounts…')
LOADING_REQUEST_DETAILS = gettext('Loading request details…')
REQUEST = gettext('REQUEST')
SCREEN_LIMIT_IS_NOT_ENABLED_IN_PARENT_APP = gettext('Screen limit is not enabled in Parent App')
CANCEL_2 = gettext('CANCEL')
REQUEST_LABEL_S = gettext('Request %(label)s')
SELECT_LABEL_S_AS_THE_REQUESTED_EXTRA_SCREEN_TIME_DURATION = gettext('Select %(label)s as the requested extra screen time duration.')
NO_LOCAL_STANDARD_ACCOUNTS_ARE_AVAILABLE_CREATE_ONE_THEN_REOPEN = gettext('No local standard accounts are available. Create one, then reopen this screen.')
NO_LOCAL_INTERACTIVE_ADMINISTRATOR_ACCOUNTS_ARE_AVAILABLE = gettext('No local interactive administrator accounts are available.')
WAITING_FOR_APPROVAL = gettext('Waiting for approval…')
REQUEST_UNAVAILABLE = gettext('Request unavailable')
REQUEST_FAILED_RETURN_TO_SIGN_IN = gettext('The request could not be completed. Please return to the sign-in screen and try again later.')
THE_REQUEST_COULD_NOT_BE_COMPLETED_PLEASE_TRY_AGAIN_LATER = gettext('The request could not be completed. Please try again later.')
VERSION_APP_VERSION_S = gettext('Version %(app_version)s')
# Translators: commit_id identifies the source code revision used to build this version.
VERSION_WITH_COMMIT = gettext('Version %(app_version)s (commit %(commit_id)s)')
WEBSITE = gettext('Website')
PRIVACY = gettext('Privacy')
PRIVACY_POLICY = gettext('Privacy policy')
SUPPORT = gettext('Support')
LICENSE = gettext('License')
LEGAL_NOTICES = gettext('Legal notices')
MALCONTENT_INTEGRATION_AND_BUNDLED_FONT_NOTICES = gettext('Malcontent integration and bundled-font notices')
USES_THE_SEPARATELY_INSTALLED_MALCONTENT_PARENTAL_CONTROLS_SERVI = gettext('Uses the separately installed Malcontent parental-controls service through public system APIs. Not affiliated with or endorsed by the Malcontent authors or GNOME.')
HELPING_FAMILIES_BUILD_HEALTHY_DIGITAL_HABITS = gettext('Helping families build healthy digital habits.')
YOU_MAY_CLOSE_THIS_DIALOG_RETRIES_CONTINUE_WHILE_THE_APP_IS_OPEN = gettext('You may close this dialog; retries continue while the app is open.')
YOUR_FEEDBACK_WAS_SENT_SUCCESSFULLY_WE_APPRECIATE_YOUR_HELP_MAKI = gettext('Your feedback was sent successfully. We appreciate your help making the app better.')
REPLY_EMAIL_OPTIONAL = gettext('Reply email (optional)')
SEND_FEEDBACK_ANONYMOUSLY = gettext('Send Feedback Anonymously?')
ANONYMOUS_FEEDBACK_EXPLANATION = gettext("You haven't provided a reply-to email address. Your feedback will be sent anonymously, and we won't be able to contact you.\n\nWe recommend adding your email so we can keep you updated and reach out if we have follow-up questions.")
SEND_ANONYMOUSLY = gettext('Send Anonymously')
ADD_EMAIL_ADDRESS = gettext('Add Email Address')
ADD_YOUR_EMAIL_ADDRESS_IF_YOU_WOULD_LIKE_A_REPLY = gettext('Add your email address if you would like a reply.')
ADD_FILES = gettext('Add files')
ATTACH_UP_TO_5_FILES_TO_YOUR_FEEDBACK = gettext('Attach up to 5 files to your feedback.')
RETRY_DIAGNOSTIC_COLLECTION = gettext('Retry diagnostic collection')
TRY_COLLECTING_THE_DIAGNOSTIC_ATTACHMENT_AGAIN = gettext('Try collecting the diagnostic attachment again.')
DOWNLOAD = gettext('Download')
SAVE_A_ZIP_CONTAINING_A_READABLE_DIAGNOSTIC_REPORT_AND_VALIDATED = gettext('Save a ZIP containing a readable diagnostic report and validated technical events.')
SHOW_PRIVACY_INFORMATION_ABOUT_FEEDBACK_AND_ATTACHMENTS = gettext('Show privacy information about feedback and attachments.')
SEND_WITHOUT_LOGS = gettext('Send without logs')
SEND_THE_FEEDBACK_WITHOUT_THE_DIAGNOSTIC_ATTACHMENT = gettext('Send the feedback without the diagnostic attachment.')
CLOSE_THE_FEEDBACK_FORM_WHILE_PRESERVING_THE_DRAFT_IN_THIS_APP = gettext('Close the feedback form while preserving the draft in this app.')
SEND_FEEDBACK = gettext('Send Feedback')
REPORT_AN_ERROR = gettext('Report an Error')
SORRY_ABOUT_THE_INCONVENIENCE = gettext('Sorry about the inconvenience')
SOMETHING_WENT_WRONG_HELP_US_FIX_IT = gettext('Something went wrong. Help us fix it by sending a report.')
SEND_ERROR_REPORT = gettext('Send Error Report')
ERROR_EDITOR_PLACEHOLDER = gettext('What were you doing when this happened?\nAny additional details can help us reproduce and fix the issue...')
SUBMIT_THE_FEEDBACK_AND_SELECTED_ATTACHMENTS = gettext('Submit the feedback and selected attachments.')
DIAGNOSTIC_LOGS_DO_NOT_COLLECT_ACCOUNT_NAMES_EMAIL_ADDRESSES_FIL = gettext('\n\nDiagnostic logs do not collect account names, email addresses, file contents, raw system journals, or exception messages. Automatic diagnostics contain validated technical events, health checks, and system information: OS and dependency versions, timezone, session type, and aggregate account counts. Names and custom version text are omitted or irreversibly replaced; identities are never hashed. Your own feedback, reply email, and selected files are separate and may contain personal information. Review them before sending.')
VIEW_FULL_PRIVACY_NOTICE = gettext('View full privacy notice')
OPEN_THE_OH_NO_PARENT_CONTROL_PRIVACY_NOTICE_IN_YOUR_BROWSER = gettext('Open the Oh No! Parent Control privacy notice in your browser.')
STOP_SENDING_AND_CLOSE = gettext('Stop sending and close')
YOU_CAN_STOP_SENDING_AND_CLOSE_THIS_REPORT = gettext('You can stop sending and close this report.')
FEEDBACK_SUBMITTED = gettext('Feedback submitted.')
THIS_SUBMISSION_CAN_NO_LONGER_BE_RETRIED_WITHIN_ITS_RETRY_WINDOW = gettext('This submission can no longer be retried within its retry window. The previous attempt may have succeeded. Sending again may submit a duplicate.')
THE_ATTACHMENTS_ARE_TOO_LARGE_REMOVE_FILES_OR_LOGS_AND_TRY_AGAIN = gettext('The attachments are too large. Remove files or logs and try again.')
LOGS_COULD_NOT_BE_PREPARED_YOU_CAN_SEND_THIS_FEEDBACK_WITHOUT_TH = gettext('Logs could not be prepared. You can send this feedback without the attachment.')
FEEDBACK_WAS_NOT_ACCEPTED_YOUR_DRAFT_IS_PRESERVED_CHECK_YOUR_FEE = gettext('Feedback was not accepted. Your draft is preserved. Check your feedback and reply address before sending again.')
SUBMISSION_STOPPED_YOUR_DRAFT_IS_PRESERVED_THE_PREVIOUS_ATTEMPT = gettext('Submission stopped. Your draft is preserved. The previous attempt may have succeeded.')
SENDING_IS_NOT_AVAILABLE_YET_YOUR_DRAFT_IS_PRESERVED = gettext('Sending is not available yet. Your draft is preserved.')
WE_MAY_CONTACT_YOU_AT_THE_EMAIL_ADDRESS_YOU_PROVIDED_IF_WE_HAVE = gettext('\n\nWe may contact you at the email address you provided if we have any follow-up questions.')
INCLUDE_A_DIAGNOSTIC_REPORT_WITH_VALIDATED_TECHNICAL_EVENTS_AND = gettext('Include a diagnostic report with validated technical events and health checks. Personal information is excluded from this report.')
READING_ATTACHMENTS = gettext('Reading attachments…')
ATTACHMENTS_OPTIONAL = gettext('Attachments (optional)')
COLLECTING_DIAGNOSTIC_INFORMATION = gettext('Collecting diagnostic information...')
LATEST_3_LOG_DATES_ZIP_ARCHIVE = gettext('Latest 3 log dates · ZIP archive')
REMOVE_LOGS = gettext('Remove logs')
RETRY_COLLECTION = gettext('Retry collection')
SAVE_COMPRESSED_LOGS_TO_EXAMINE_THEM_BEFORE_SENDING = gettext('Save compressed logs to examine them before sending')
FEEDBACK_PRIVACY = gettext('Feedback privacy')
CLOSE_THE_FEEDBACK_PRIVACY_INFORMATION = gettext('Close the feedback privacy information.')
STOP_THE_PENDING_REPORT_AND_CLOSE_IT = gettext('Stop the pending report and close it.')
SUBMIT_AGAIN_MAY_DUPLICATE = gettext('Submit again (may duplicate)')
SUBMIT_THE_PRESERVED_FEEDBACK_AGAIN_WHEN_THE_EARLIER_RESULT_IS_U = gettext('Submit the preserved feedback again when the earlier result is uncertain.')
THANK_YOU_FOR_YOUR_FEEDBACK = gettext('Thank you for your feedback!')
CLOSE_THE_FEEDBACK_CONFIRMATION = gettext('Close the feedback confirmation.')
DIAGNOSTICS_UNAVAILABLE = gettext('Diagnostics unavailable')
RETRY_COLLECTION_OR_SEND_WITHOUT_DIAGNOSTICS = gettext('Retry collection or send without diagnostics.')
ADD_LOGS = gettext('Add logs')
REMOVE = gettext('Remove')
ADD_FEEDBACK_ATTACHMENTS = gettext('Add feedback attachments')
ATTACH_AT_MOST_TRANSPORT_MAX_ATTACHMENT_COUNT_S_FILES = gettext('Attach at most %(transport_MAX_ATTACHMENT_COUNT)s files.')
PREVIEW_IS_NOT_AVAILABLE = gettext('Preview is not available')
PREVIEW = gettext('Preview')
SEE_SCREEN_TOP = gettext('See screen top')
FILE_ATTACHMENT = gettext('File attachment')
REMOVE_ATTACHMENT_NAME_S = gettext('Remove %(attachment_name)s')
REMOVE_THIS_FILE_FROM_THE_FEEDBACK = gettext('Remove this file from the feedback.')
LOGS_READY_TO_REVIEW = gettext('Logs ready to review')
DOWNLOAD_DIAGNOSTIC_LOGS = gettext('Download diagnostic logs')
DOWNLOADED_READY_TO_EXAMINE = gettext('Downloaded · Ready to examine')
HELP_US_MAKE_THINGS_BETTER = gettext('Help us make things better')
ANONYMOUS_BY_DEFAULT = gettext('Anonymous by default')
ADD_YOUR_EMAIL_IF_YOU_D_LIKE_A_REPLY_OTHERWISE_YOUR_FEEDBACK_IS = gettext('Add your email if you’d like a reply. Otherwise, your feedback is anonymous.')
NO_LOGS_ATTACHED = gettext('No logs attached')
LATEST_3_LOG_DATES_SYSTEM_INFORMATION_ZIP_ARCHIVE = gettext('Latest 3 log dates · System information · ZIP archive')
YOUR_FEEDBACK_CAN_BE_SENT_WITHOUT_LOGS = gettext('Your feedback can be sent without logs.')
REMOVE_ATTACHMENT = gettext('Remove attachment')
COULD_NOT_SAVE_LOGS_TRY_ANOTHER_LOCATION = gettext('Could not save logs. Try another location.')
REVIEW_THE_ERROR_DETAILS_BELOW_BEFORE_SENDING = gettext('Review the error details below before sending.')
SHARE_A_PROBLEM_SUGGESTION_OR_IDEA = gettext('Share a problem, suggestion, or idea.')
COULD_NOT_CHOOSE_ATTACHMENTS_TRY_AGAIN = gettext('Could not choose attachments. Try again.')
COULD_NOT_READ_ONE_OR_MORE_ATTACHMENTS_TRY_DIFFERENT_FILES = gettext('Could not read one or more attachments. Try different files.')
COULD_NOT_CHOOSE_A_DOWNLOAD_LOCATION_TRY_AGAIN = gettext('Could not choose a download location. Try again.')
SOMETHING_WENT_WRONG = gettext('Something went wrong')
THE_OPERATION_COULD_NOT_BE_COMPLETED_PLEASE_TRY_AGAIN_LATER = gettext('The operation could not be completed. Please try again later.')
ERROR_REPORT_UNAVAILABLE = gettext('Error report unavailable')
THE_FEEDBACK_DIALOG_COULD_NOT_BE_OPENED_PLEASE_TRY_AGAIN_LATER = gettext('The feedback dialog could not be opened. Please try again later.')
CLOSE_THE_ERROR_REPORT_NOTICE = gettext('Close the error report notice.')
FEEDBACK_REPLY_EMAIL_ADDRESSES_ATTACHMENTS_AND_DIAGNOSTIC_LOGS_A = gettext('Feedback, reply email addresses, attachments, and diagnostic logs are emailed to support. Retention depends on our support mailbox and service providers, including their backup policies. We do not currently guarantee deletion within a fixed period.')
ENTER_A_SINGLE_LINE_FEEDBACK_TITLE_OF_AT_MOST_200_CHARACTERS = gettext('Enter a single-line feedback title of at most 200 characters.')
PLEASE_ENTER_YOUR_FEEDBACK = gettext('Please enter your feedback.')
YOUR_FEEDBACK_CONTAINS_AN_UNSUPPORTED_HIDDEN_CHARACTER_PLEASE_RE = gettext('Your feedback contains an unsupported hidden character. Please retype it and try again.')
FEEDBACK_MUST_BE_AT_MOST_5_000_UTF_16_CHARACTERS_SOME_EMOJI_COUN = gettext('Feedback must be at most 5,000 UTF-16 characters (some emoji count as two).')
THE_FORMATTED_FEEDBACK_IS_TOO_COMPLEX_REMOVE_SOME_FORMATTING_AND = gettext('The formatted feedback is too complex. Remove some formatting and try again.')
ENTER_A_VALID_EMAIL_ADDRESS_OR_LEAVE_IT_BLANK = gettext('Enter a valid email address, or leave it blank')
THE_APP_VERSION_IS_INVALID_PLEASE_UPDATE_THE_APPLICATION = gettext('The app version is invalid. Please update the application.')
ATTACH_AT_MOST_MAX_ATTACHMENT_COUNT_S_FILES = gettext('Attach at most %(MAX_ATTACHMENT_COUNT)s files.')
ONE_OR_MORE_ATTACHMENTS_ARE_INVALID = gettext('One or more attachments are invalid.')
EACH_ATTACHMENT_MUST_BE_5_MB_OR_SMALLER = gettext('Each attachment must be 5 MB or smaller.')
ATTACHMENTS_AND_DIAGNOSTIC_LOGS_MUST_TOTAL_8_MB_OR_LESS = gettext('Attachments and diagnostic logs must total 8 MB or less.')

# Translators: Compact units in remaining-time displays; keep these short.
COMPACT_HOURS = gettext('%(count)dh')
COMPACT_MINUTES = gettext('%(count)dm')
COMPACT_SECONDS = gettext('%(count)ds')
REST_OF_DAY = gettext('Rest of the day')
# Translators: Product-owned PolicyKit prompt. target is an account label;
# duration is a localized duration or the translated Rest of the day label.
# Keep each complete prompt together; the authentication agent owns its controls.
# Keep the blank line before the soft-app status; ✓/✗ show the selected state.
POLKIT_GRANT = gettext('Grant access to %(target)s\nfor %(duration)s\n\n✗ Soft-blocked not allowed')
POLKIT_GRANT_SOFT_APPS = gettext('Grant access to %(target)s\nfor %(duration)s\n\n✓ Soft-blocked apps allowed')
# Translators: As the prompt above, when no soft-app time is left: soft-blocked
# apps are allowed for the same duration.
POLKIT_GRANT_SOFT_APPS_FOR = gettext(
    'Grant access to %(target)s\nfor %(duration)s\n\n✓ Soft-blocked apps allowed for %(duration)s')
# Translators: As the prompt above, adding duration to the soft-app time that is
# left. total is the resulting localized duration for soft-blocked apps.
POLKIT_GRANT_SOFT_APPS_MORE = gettext(
    'Grant access to %(target)s\nfor %(duration)s\n\n'
    '✓ Soft-blocked apps allowed for %(duration)s more, %(total)s in total')
# Translators: As the prompt above, when soft-blocked apps are blocked but some
# time for them is left: that time stays and this approval adds none to it.
POLKIT_GRANT_NO_ADDED_SOFT_APP_TIME = gettext(
    'Grant access to %(target)s\nfor %(duration)s\n\n✗ No added time for soft-blocked apps')
# Translators: PolicyKit prompt paragraph after the prompt above. duration is
# the localized time left for soft-blocked apps, which this approval keeps.
POLKIT_SOFT_APP_TIME_STAYS = gettext('Soft-blocked apps stay allowed for the %(duration)s left.')
# Translators: PolicyKit prompt paragraph for immediate use of approved time.
POLKIT_APPROVE_NOW = gettext('Start the approved time now.')
# Translators: PolicyKit prompt paragraph for saving approved time, including when the soft-app choice applies.
POLKIT_APPROVE_LATER = gettext('Save the approved time for later. The app choice applies when the saved time is used.')
# Translators: duration is the current amount of saved time that approval will replace.
POLKIT_REPLACES_SAVED = gettext('This replaces %(duration)s of saved time with access until midnight.')
# Translators: time is the local clock time when the existing approval ends.
POLKIT_REPLACES_DEADLINE = gettext('This replaces the current approval, which ends at %(time)s.')
# Translators: Separator between nonzero hour, minute and second duration units.
DURATION_LIST_SEPARATOR = pgettext('duration list separator', ', ')
SELECT_ACCOUNT = gettext('Select an account to manage')
SELECT_ADMINISTRATOR = gettext('Select an approving administrator')
SELECT_DURATION = gettext('Select a duration')
INVALID_REQUEST_MINUTES = gettext('Enter a number from %(minimum)s to %(maximum)s minutes.')
INVALID_DURATION_RANGE = gettext('Allowed range: %(minimum)s – %(maximum)s %(unit)s.')
DAILY_ALLOWANCE_DESCRIPTION = gettext('Daily allowance: %(duration)s')
SELECTED_DAILY_ALLOWANCE_DESCRIPTION = gettext('Selected daily allowance: %(duration)s')
COUNTDOWN_ACTION = gettext('%(action)s (%(count)d)')
PREPARING_FEEDBACK = gettext('Preparing feedback… %(hint)s')
SENDING_FEEDBACK = gettext('Sending feedback… %(hint)s')
COPYRIGHT = gettext('© 2026 %(vendor)s\nGPL-3.0-only · No warranty.')
ABOUT_DETAIL_LABEL = gettext('%(label)s: %(value)s')
OPEN_ABOUT_DETAIL = gettext('Open the product information: %(label)s.')
FEEDBACK_FILENAME = gettext('Choose an attachment with a valid filename.')
FEEDBACK_SHORT_FILENAME = gettext('Choose an attachment with a shorter valid filename.')
YOUR_FEEDBACK = gettext('Your feedback')
EDITOR_DESCRIPTION = gettext('Write and format feedback. Use the toolbar for headings, bold, italic, underline, lists, quotes, code, links, attachments, and remove formatting.')
EDITOR_PLACEHOLDER = gettext('Describe your idea, or what happened and what you expected...')
TEXT_STYLE = gettext('Text style')
NORMAL_TEXT = gettext('Normal text')
HEADING_1 = gettext('Heading 1')
HEADING_2 = gettext('Heading 2')
BOLD = gettext('Bold')
ITALIC = gettext('Italic')
UNDERLINE = gettext('Underline')
STRIKETHROUGH = gettext('Strikethrough')
NUMBERED_LIST = gettext('Numbered list')
BULLETED_LIST = gettext('Bulleted list')
QUOTE = gettext('Quote')
CODE_BLOCK = gettext('Code block')
INSERT_LINK = gettext('Insert link')
ADD_ATTACHMENT = gettext('Add attachment')
REMOVE_FORMATTING = gettext('Remove formatting')
FEEDBACK_FORMATTING = gettext('Feedback formatting')
LINK_TARGET = gettext('Link target')
LINK_EDITOR = gettext('Link editor')
OPEN_LINK_PREVIEW = gettext('Open link preview')
SAVE_LINK = gettext('Save link')
EDIT_LINK = gettext('Edit link')
REMOVE_LINK = gettext('Remove link')
ERROR_CATEGORIES = gettext('Error categories: %(categories)s')
# Translators: Attachment sizes use the existing 1024-byte scale. Localize the unit.
KILOBYTES = gettext('%(size)s KB')
MEGABYTES = gettext('%(size)s MB')
# Translators: Fractional hours need their own form, outside gettext integer plurals.
FRACTIONAL_HOURS = gettext('%(count)g hours')
NUMBERED_LIST_ITEM = gettext('numbered list item')
BULLETED_LIST_ITEM = gettext('bulleted list item')
COUNTDOWN_ANIMATION = gettext('One minute count down animation')
COUNTDOWN_ANIMATION_DESCRIPTION = gettext('Enable or disable the visual countdown animation during the final minute.')
PANEL_DESCRIPTION = gettext('Read the remaining time or open the request-more-time form. Open the context menu for countdown animation settings.')
PANEL_TOOLTIP = gettext('• Time remaining: %(time)s\n• Click to request more time for this session.\n• Right-click for more options.')
# Translators: Shown instead of the line above while game time is left.
# The desktop locks when the game time runs out.
PANEL_GAME_TOOLTIP = gettext('• Game time remaining: %(time)s\n• Click to request more time for this session.\n• Right-click for more options.')
PANEL_REQUEST_TIME = gettext('Request time, %(time)s')
MORE_ACCOUNT_CHOICES = gettext('Show more account choices')
MORE_ACCOUNT_CHOICES_DESCRIPTION = gettext('Reveal the previous or next account choices.')
CHOOSE_ACCOUNT = gettext('Choose an account.')
SELECT_ACCOUNT_NAME = gettext('Select %(name)s.')
SELECTED_ACCOUNT = gettext('Selected account: %(name)s.')
FILTER_DESCRIPTION = gettext('Choose which rules are shown in the app list.')
SHOW_APPS_RULE = gettext('Show apps with this rule.')
REQUEST_SCREEN_SCROLL = gettext('Request screen scroll')
REQUEST_SCREEN_SCROLL_DESCRIPTION = gettext('Scroll the request screen when its content overflows.')


def minute_count(count):
    return ngettext('%(count)d minute', '%(count)d minutes', count) % {'count': count}


def hour_count(count):
    if count != int(count):
        if 0 <= count < 2:
            # French and Brazilian Portuguese use the singular below two;
            # other supported languages retain their decimal form here.
            return pgettext('fractional hours below two', '%(count)g hours') % {'count': count}
        return FRACTIONAL_HOURS % {'count': count}
    return ngettext('%(count)g hour', '%(count)g hours', int(count)) % {'count': count}


def second_count(count):
    return ngettext('%(count)d second', '%(count)d seconds', count) % {'count': count}


def attachments_ready(count):
    return ngettext('%(count)d file attachment ready.', '%(count)d file attachments ready.', count) % {'count': count}


def byte_count(count):
    return ngettext('%(count)d byte', '%(count)d bytes', count) % {'count': count}


def retry_seconds(count):
    return ngettext('Could not confirm submission. Retrying in %(count)d second…',
                    'Could not confirm submission. Retrying in %(count)d seconds…', count) % {'count': count}


SAVE_GRANT_FAILED = gettext('Could not save the one-time grant. Please try again later.')
SAVE_SCREEN_TIME_FAILED = gettext('Could not save screen-time settings. Please try again later.')
SAVE_APP_ACCESS_FAILED = gettext('Could not save app access. Please try again later.')
# Translators: child_name is the child's display name. Shown when the parent saves App Limits or
# screen-time settings while a one-time grant that allows soft blocked apps is running.
SETTINGS_WAIT_FOR_PAUSE_OR_REVOKE = gettext(
    "Changes can't be made while %(child_name)s's one-time grant with soft blocked apps allowed is running. "
    "Please pause %(child_name)s's timer at the station or in the child overlay, or revoke the one-time grant.")
# Translators: child_name is the child's display name. Same as above for a grant that
# lasts until a set time, such as rest of the day, which cannot be paused.
SETTINGS_WAIT_FOR_REVOKE = gettext(
    "Changes can't be made while %(child_name)s's one-time grant with soft blocked apps allowed is running. "
    "Please revoke the one-time grant.")
TIME_REMAINING_NOTIFICATION = gettext('%(time)s left')
DISMISS = gettext('Dismiss')
TIME_REMAINING_SAVE_GAMES_NOTIFICATION = gettext('%(time)s left, save your games!')
# Translators: A reminder while game time is left. time is a
# duration such as "5 minutes", giving "5 minutes left for games".
TIME_REMAINING_GAMES_NOTIFICATION = gettext('%(time)s left for games')
REMINDERS = gettext('Reminders')
ADD = gettext('Add')
PRESET_TIMES = gettext('Preset Times')
ADD_PRESET_TIME = gettext('Add Preset Time')
EDIT_PRESET_TIME = gettext('Edit Preset Time')
TIME_DURATION = gettext('Time duration')
HOURS = gettext('hours')
ALWAYS_AVAILABLE = gettext('Always available')
PRESET_TIMES_HELP = gettext('Choose which time options appear in the request form. You can add, edit, or remove presets. Presets are automatically sorted.')
DUPLICATE_PRESET = gettext('This preset time already exists.')
INVALID_PRESET_DURATION = gettext('Enter a duration from %(minimum)s to %(maximum)s seconds, using whole seconds.')
EDIT_REMINDER = gettext('Edit reminder')
DELETE_REMINDER = gettext('Delete reminder')
REMINDER_TEXT = gettext('Reminder text (optional)')
SECONDS = gettext('seconds')
INVALID_REMINDER = gettext('Invalid reminder')
INVALID_NUMBER = gettext('Enter a valid number.')
TRY_AGAIN = gettext('Try again')
ADD_REMINDER = gettext('Add reminder')
REMINDER_TEXT_HELP = gettext('%(child_name)s, this is the default message you’ll see. To change it, write your own below:')
WHEN_TO_SHOW = gettext('When to show')
REMINDER_TIMING_HELP = gettext('The reminder will be shown when the remaining time reaches:')
DUPLICATE_REMINDER = gettext('Choose a different "When to show" to avoid duplicate reminders.')
SHOW_REMINDERS_IN_FULL_SCREEN_APPS = gettext('Show reminders in full screen apps (games, videos, etc.)')

BY_SOURCE = {value.source: value for value in globals().copy().values()
             if hasattr(value, 'source')}
