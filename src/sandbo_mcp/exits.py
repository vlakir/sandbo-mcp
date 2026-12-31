"""A way out for every refusal: closed local texts, never text from the cabinet.

Each entry says what the agent does itself and, where the owner decides, one
question with one or two options. An option is an offer: the owner's no ends it.
"""

from sandbo_mcp.prompts import limit_offer, text

_CABINET = 'https://sandbo.ru/cabinet/'
_WAIT = (
    (
        'Wait for Retry-After, or two minutes without it. Before repeating a check read '
        'upload_status: it may have finished. An account can also read projects and '
        'reports; a guest cannot. After two repeats ask the owner once: try again later, or stop here?'
    ),
    (
        'Подожди Retry-After, а без него две минуты. До повтора проверки прочитай '
        'upload_status: она могла завершиться. В аккаунте доступны ещё projects и reports, '
        'гостю — нет. После двух повторов спроси владельца один раз: попробовать позже или остановиться?'
    ),
)
_LOGIN = (
    (
        'Ask the owner once: “Open the browser to sign in to Sandbo?” On yes, start '
        'sign-in in your MCP client; https://sandbo.ru/docs/start.md says how. If it '
        'cannot sign in, offer the temporary client from the same page, then a ZIP '
        f'upload at {_CABINET} after free sign-up.'
    ),
    (
        'Спроси владельца один раз: «Открыть браузер, чтобы войти в Sandbo?» После '
        '«да» начни вход в своём клиенте MCP, порядок — на '
        'https://sandbo.ru/docs/start.md. Если клиент не умеет входить, предложи '
        'временный клиент с той же страницы, затем загрузку ZIP на '
        f'{_CABINET} после бесплатной регистрации.'
    ),
)
_PRACTICE = (
    (
        'Practice is optional. Read sandbo://training instead, or offer the owner to '
        'check their own project.'
    ),
    (
        'Тренировка необязательна. Прочитай sandbo://training или предложи владельцу '
        'проверить его проект.'
    ),
)
_ZIP_INSTEAD = (
    (
        'If the repository is private or GitHub or GitFlic does not answer, ask the owner '
        'once: check a ZIP of this version instead? Build it, show its contents and call '
        'start_upload only after consent.'
    ),
    (
        'Если репозиторий закрыт или GitHub либо GitFlic не отвечает, спроси владельца '
        'один раз: проверить ZIP этой версии? Собери его, покажи состав и вызови '
        'start_upload только после согласия.'
    ),
)
_LIMIT = (
    (
        'Check account now. Follow renewal_prompt first; otherwise only address the '
        'blocking limit. Saved reports stay available. '
    ),
    (
        'Сейчас проверь account. Приоритет у renewal_prompt, иначе предлагай только '
        'решение для мешающего лимита. Готовые отчёты доступны. '
    ),
)
_GENERAL = (
    (
        'Name the reason to the owner in one sentence. Check account, then repeat once '
        f'if no check could have started. Otherwise offer a ZIP upload at {_CABINET} '
        'after free sign-up, or a letter to support@sandbo.ru with this code. Send no '
        'code or tokens.'
    ),
    (
        'Назови владельцу причину одной фразой. Проверь account и повтори один раз, если '
        f'проверка не могла начаться. Иначе предложи загрузить ZIP на {_CABINET} после '
        'бесплатной регистрации или написать на support@sandbo.ru с этим кодом. Код '
        'проекта и токены не отправляй.'
    ),
)
_ARGUMENTS = (
    (
        'Correct the call yourself using inputSchema from tools/list. Take IDs from '
        'account, start_upload or upload_status; an account can also use projects and '
        'reports, a guest cannot. Ask the owner only about a value that they '
        'alone know.'
    ),
    (
        'Исправь вызов сам по inputSchema из tools/list. Идентификаторы возьми из '
        'account, start_upload или upload_status. В аккаунте доступны ещё projects и '
        'reports, гостю — нет. Спрашивай владельца только о том, что '
        'знает лишь он.'
    ),
)
# An agent whose call was refused told the owner the mark was there.
_NOT_MARKED = (
    'Not marked: this call saved nothing. Do not tell the owner that you marked it. ',
    'Не отмечено: этот вызов ничего не сохранил. Не говори владельцу, что отметил. ',
)
_VERDICTS = (
    (
        'Send report_id and verdicts, a list of 1 to 50 objects with '
        'exactly two fields: {"finding_id": "…", "verdict": "confirmed"}, "rejected" or "unclear". '
        'Take finding_id from findings with part="check". There is no field for the '
        'reason: tell it to the owner in the chat.'
    ),
    (
        'Передай report_id и verdicts — список от 1 до 50 объектов '
        'ровно с двумя полями: {"finding_id": "…", "verdict": "confirmed"}, '
        '"rejected" или "unclear". finding_id бери из findings с part="check". Поля для причины нет: '
        'скажи её владельцу в чате.'
    ),
)
_REQUEST = (
    (
        'Correct the request yourself: one JSON-RPC object, Content-Type: '
        'application/json. A ZIP goes only to upload_url from start_upload.'
    ),
    (
        'Исправь запрос сам: один объект JSON-RPC, Content-Type: application/json. ZIP '
        'отправляй только на upload_url из start_upload.'
    ),
)

OFFERS: dict[str, tuple[str, str]] = {
    'apps_limit': (
        _LIMIT[0] + 'A new version of a connected project needs no new slot. The '
        'owner can also remove an unneeded project in the cabinet.',
        _LIMIT[1] + 'Новой версии уже подключённого проекта место не нужно. Владелец '
        'может также удалить ненужный проект в кабинете.',
    ),
    'auth_required': _LOGIN,
    'bad_request': _REQUEST,
    'check_failed': (
        'Follow message. Read upload_status, then report: a result may already exist. '
        'An account can also read projects and reports; a guest cannot. If there is no '
        'result, repeat once. ' + _ZIP_INSTEAD[0],
        'Выполни указание из message. Прочитай upload_status, затем report: результат мог '
        'сохраниться. В аккаунте доступны ещё projects и reports, гостю — нет. '
        'Если результата нет, повтори один раз. ' + _ZIP_INSTEAD[1],
    ),
    'check_in_progress': _WAIT,
    'conflict': (
        (
            'Leave each rule only in disable or only in enable. If the owner’s wish is '
            'unclear, ask which one they want.'
        ),
        (
            'Оставь каждое правило только в disable или только в enable. Если желание '
            'владельца неясно, спроси, что выбрать.'
        ),
    ),
    'critical_confirmation_required': (
        (
            'Nothing changed. Retell this risk to the owner in plain words and '
            'ask. Call again with confirm_critical="true" only after an explicit '
            'yes from the owner in this chat.'
        ),
        (
            'Ничего не изменено. Перескажи владельцу этот риск простыми словами '
            'и спроси. Повтори вызов с confirm_critical="true" только после его '
            'явного «да» в этом чате.'
        ),
    ),
    'finding_not_found': (
        'Call findings for this report_id and take a current finding_id.',
        'Вызови findings для этого report_id и возьми действующий finding_id.',
    ),
    'finding_revoked': (
        'The owner already replaced this key. Take the next finding from findings.',
        'Владелец уже заменил этот ключ. Возьми следующую находку из findings.',
    ),
    'insufficient_scope': (
        (
            'If the owner did not allow running checks, ask once: sign in again and '
            'allow it? For a guest, a ZIP check and its report work now; Git, practice '
            'and rechecks need a free account: https://sandbo.ru/oauth/guest keeps the '
            'project.'
        ),
        (
            'Если владелец не разрешал запуск проверок, спроси один раз: войти заново и '
            'разрешить? Гостю сейчас доступны проверка ZIP и отчёт. Для Git, тренировки и '
            'recheck нужен бесплатный аккаунт: https://sandbo.ru/oauth/guest сохранит '
            'проект.'
        ),
    ),
    'invalid_arguments': _ARGUMENTS,
    'invalid_url': (
        (
            'Take the exact GitHub or GitFlic address from the owner. For another host '
            'or a private repository offer a ZIP: build it, show its contents and call '
            'start_upload only after consent.'
        ),
        (
            'Возьми у владельца точный адрес GitHub или GitFlic. Для другой площадки или '
            'закрытого репозитория предложи ZIP: собери его, покажи состав и вызови '
            'start_upload только после согласия.'
        ),
    ),
    'login_required': _LOGIN,
    'no_sources': (
        (
            'Sandbo read no program code here: this is not a clean result. Check the '
            'archive root first. If the language is not supported (list: '
            'https://sandbo.ru/), say so, report what other sections found and '
            'offer to send the language to support@sandbo.ru.'
        ),
        (
            'Программного кода Sandbo здесь не прочитал: это не чистый результат. '
            'Сначала проверь корень архива. Если язык не поддерживается (список: '
            'https://sandbo.ru/), скажи об этом, перескажи результат других '
            'разделов и предложи написать о языке на support@sandbo.ru.'
        ),
    ),
    'not_found': (
        (
            'Take current IDs from account or upload_status; an account can also use projects '
            'and reports, a guest cannot. If the item is missing, it may '
            'belong to another account: ask the owner which account to sign in to.'
        ),
        (
            'Возьми действующие идентификаторы из account или upload_status. В аккаунте '
            'доступны ещё projects и reports, гостю — нет. Если объекта нет, он '
            'может быть в другом аккаунте: спроси владельца, в какой войти.'
        ),
    ),
    'payload_too_large': _REQUEST,
    'project_mismatch': (
        (
            'Compare the root and file list with the first ZIP, correct them and show the '
            'owner. The new version needs new consent. If this is another project, ask '
            'once: check it separately in a free account?'
        ),
        (
            'Сверь корень и список файлов с первым ZIP, исправь и покажи владельцу. Для '
            'новой версии нужны новые согласия. Если это другой проект, спроси один раз: '
            'проверить его отдельно в бесплатном аккаунте?'
        ),
    ),
    'quota_exhausted': (
        _LIMIT[0] + 'If no plan helps, offer to continue next month and work on the '
        'findings you already have.',
        _LIMIT[1] + 'Если тариф не поможет, предложи продолжить в следующем месяце, а '
        'пока заняться уже найденным.',
    ),
    'rate_limited': _WAIT,
    'reason_too_long': (
        'Shorten the reason to 500 characters without changing its meaning.',
        'Сократи причину до 500 знаков, не меняя смысла.',
    ),
    'repo_not_verified': (
        _LIMIT[0] + 'Ownership can be verified for free with a .sandbo-verify file. '
        'The other way is a ZIP: call start_upload only after consent.',
        _LIMIT[1] + 'Владение можно бесплатно подтвердить файлом .sandbo-verify. '
        'Другой путь — ZIP: вызови start_upload только после согласия.',
    ),
    'service_unavailable': _WAIT,
    'too_many': (
        'Nothing changed. Ask the owner which rules matter most and switch off fewer.',
        'Ничего не изменено. Спроси владельца, какие правила важнее, и отключи меньше.',
    ),
    'too_many_uploads': (
        (
            'Finish an upload you have already started. Unused addresses expire in 15 '
            'minutes, then call start_upload again.'
        ),
        (
            'Заверши уже начатую загрузку. Неиспользованные адреса истекут через 15 минут, '
            'затем снова вызови start_upload.'
        ),
    ),
    'too_many_verdicts': (
        (
            'The earlier marks stay. Tell the owner the rest of '
            'your conclusions in the chat, the important first.'
        ),
        (
            'Прежние отметки остались. Остальные выводы расскажи '
            'владельцу в чате, начиная с важных.'
        ),
    ),
    'training_disabled': _PRACTICE,
    'training_limit': _PRACTICE,
    'training_locked': (
        (
            'Practice always runs every rule. Change the set for the owner’s own project: '
            'take its project_id from projects.'
        ),
        (
            'Тренировка всегда идёт полным набором. Меняй набор у проекта владельца: '
            'возьми его project_id из projects.'
        ),
    ),
    'training_unavailable': _PRACTICE,
    'unavailable': _PRACTICE,
    'unknown_rules': (
        'Find the rule with check_settings and query, then repeat with its exact ID.',
        'Найди правило через check_settings с query и повтори с точным ID.',
    ),
    'unsupported_media_type': _REQUEST,
    'upload_expired': (
        (
            'Read upload_status first. If no check ran, call start_upload again for the '
            'same archive.'
        ),
        (
            'Сначала прочитай upload_status. Если проверки не было, снова вызови '
            'start_upload для того же архива.'
        ),
    ),
    'upload_invalid': (
        (
            'Follow message first. Rebuild the ZIP yourself: the project root, no .git, dependencies, builds, '
            'media or data dumps. If it is still too big, offer the owner to check '
            'the most important part; an account can check parts as separate projects, each spends a check. '
            'Show the contents: the new version needs new consent.'
        ),
        (
            'Сначала выполни указание из message. Собери ZIP заново сам: корень проекта, без .git, зависимостей, сборок, медиа '
            'и дампов. Если он всё ещё велик, предложи владельцу проверить самую важную '
            'часть. В аккаунте части можно проверить отдельными проектами, каждая тратит проверку. Покажи '
            'состав: для новой версии нужны новые согласия.'
        ),
    ),
    'verdict_not_allowed': (
        (
            'Only findings with part="check" take a mark: repeat without the others and '
            'do not say you marked them. If you disagree with a finding of another part, '
            'tell the owner why: only the owner can accept it, in the report in the '
            'cabinet.'
        ),
        (
            'Отметить можно только находки с part="check": повтори без остальных и не '
            'говори, что отметил их. Не согласен с находкой другой части — объясни '
            'владельцу почему: принять её может только он, в отчёте в кабинете.'
        ),
    ),
}
_GIT = frozenset({'service_unavailable', 'repo_not_verified'})


def offer(code: object, tool: str = '', *, guest: bool = False) -> str:
    """The next step for one code; an unknown code still gets a way out."""
    if guest and code == 'quota_exhausted':
        return limit_offer(guest=True)
    if tool == 'finding_verdicts' and code == 'invalid_arguments':
        return text(*_NOT_MARKED) + text(*_VERDICTS)
    hint = text(*OFFERS.get(str(code), _GENERAL))
    if tool == 'finding_verdicts':
        hint = text(*_NOT_MARKED) + hint
    if tool == 'check_project' and code in _GIT:
        hint += ' ' + text(*_ZIP_INSTEAD)
    return hint
