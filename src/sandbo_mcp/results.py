"""Closed result vocabulary. Only local templates may produce MCP control text."""

import re
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sandbo_mcp.exits import offer
from sandbo_mcp.prompts import (
    consent,
    earlier,
    fix_prompt,
    free_repeat,
    give_back,
    limit_offer,
    look,
    not_marked,
    nothing_found,
    question,
    renewal_offer,
    report_gap,
    sift,
    text,
    unfinished,
    upload_guidance,
    why_rejected,
)
from sandbo_mcp.retelling import ready

if TYPE_CHECKING:
    from sandbo_mcp.core import Access

_RULES = ' disabled applied_count newer'
_RETOLD = ' verdicts begin_with rest rejected_dangerous waiting waiting_dangerous unchecked unchecked_ru'
_CHECK = (
    'report_id report_url project_id time status cached charged found parts sections'
    + _RULES
)
_CONNECTION = 'connected verified status repo platform project_id link marker'
_FIELDS = {
    'account': 'plan scope rights checks_month unverified_checks_month apps '
    'upload_limit_bytes training declarations_enabled renewal_prompt',
    'start_upload': 'upload_id upload_url method expires_in expires_at max_bytes '
    'upload_limit_bytes project_id name human_alternative declaration',
    'upload_status': 'upload_id project_id status human_alternative report_id declaration '
    'report_url error message hint' + _RULES,
    'training_project': 'project project_id archive_url fixed_archive_url sha256 '
    'upload_id upload_url expected_findings info message',
    'projects': 'projects',
    'reports': 'project reports',
    'report': 'report_id project time sha status found verdict counts parts verdicts '
    'begin_with rest rejected_dangerous waiting waiting_dangerous unchecked unchecked_ru sections rules '
    'report_url' + _RULES,
    'findings': 'report_id count findings sections report_url' + _RETOLD + _RULES,
    'finding_verdicts': 'report_id recorded report_url' + _RETOLD,
    'fix_prompt': 'report_id findings sections',
    'compare_reports': 'status before after gaps counts categories',
    'check_project': _CHECK + ' declaration',
    'recheck': _CHECK,
    'connect_project': _CONNECTION,
    'connection_status': _CONNECTION,
    'check_settings': 'project_id project total enabled disabled groups journal '
    'rules_url matched catalog changed changes message',
}
_GUEST_FIELDS = {
    'account': 'mode project_id expires_at checks max_bytes manage_url tools '
    'declarations_enabled',
    'start_upload': 'upload_id upload_url method expires_in expires_at max_bytes '
    'upload_limit_bytes project_id name declaration',
    'upload_status': 'upload_id project_id status report_id report_url error message declaration',
    'report': _FIELDS['report'] + ' receipt manage_url',
}
_PROJECT = 'project_id repo name forge verified operator zip training web'
_SUMMARY = 'report_id time status found'
_BUDGET = 'used limit remaining'
_FINDING = (
    'finding_id source rule severity path line title action revoked suspected '
    'level package version fixed_version partial_fix advisories advisories_count '
    'places places_total routes routes_total part accepted verdict '
    'plain threat'
)
_COMPARISON = (
    'report_id sha rules coverage code_files input privacy_files checks manifests '
    'registry_checked finding_id mark'
)
_CATEGORIES = 'no_longer_detected remaining appeared not_comparable'
_SECTIONS = 'code privacy dependencies registry'
_NESTED = {
    'renewal_prompt': 'period_id window period_end',
    'rights': 'checks reports max_apps mr_checks exports',
    'checks_month': _BUDGET,
    'unverified_checks_month': _BUDGET,
    'apps': _BUDGET,
    'checks': _BUDGET,
    'training': 'available hour day hour_limit day_limit',
    'project': _PROJECT,
    'projects': _PROJECT + ' last_report',
    'reports': _SUMMARY,
    'last_report': _SUMMARY,
    'marker': 'file line',
    'info': 'available schema title description archive_url archive_sha256 '
    'archive_bytes archive_files fixed_archive_url fixed_sha256 fixed_bytes '
    'fixed_files findings fixed_findings documentation',
    'findings': _FINDING,
    'begin_with': 'title threat title_ru threat_ru label finding_ids total',
    'rest': 'fix check law',
    'waiting': 'finding_id title title_ru path line',
    'expected_findings': _FINDING,
    'fixed_findings': _FINDING,
    'verdict': 'red yellow question revoked',
    'counts': 'red yellow question ' + _CATEGORIES,
    'parts': 'fix check law',
    'verdicts': 'confirmed rejected unclear left',
    'rules': 'code privacy prompts osv_layout registry_synced_at',
    'sections': _SECTIONS,
    'receipt': 'terms consented_at expires_at project_id checks_allowed scope '
    'snapshot report_id checked_at status rules sections verdict findings signature declaration',
    'partial_fix': 'version closes remaining new',
    'places': 'path line',
    'routes': 'route path line kind',
    'declaration': 'operation ownership received_at snapshot repo_name',
    'signature': 'version algorithm kid value',
    'disabled': 'rule title critical reason author at',
    'newer': 'count examples',
    'examples': 'rule title critical',
    'groups': 'group title total enabled selected',
    'catalog': 'rule group title critical enabled',
    'journal': 'at action rules reason channel',
    'changes': 'action rules',
    'before': _COMPARISON,
    'after': _COMPARISON,
    'coverage': _SECTIONS,
    'gaps': _SECTIONS,
    'categories': _CATEGORIES,
    **dict.fromkeys(
        _SECTIONS.split(), 'status rules complete advisories reasons failure'
    ),
    **dict.fromkeys(_CATEGORIES.split(), 'source rule before after needs_human reason'),
}
_UPLOAD = re.compile(r'https://sandbo\.ru/mcp/upload/[a-zA-Z0-9_-]{43}')


def _check_nested(key: str, value: object) -> None:
    if isinstance(value, list):
        for child in value:
            if isinstance(child, list):
                raise TypeError
            _check_nested(key, child)
    elif isinstance(value, dict):
        if key not in _NESTED or not value.keys() <= set(_NESTED[key].split()):
            raise ValueError
        for field, child in value.items():
            _check_nested(field, child)


def _comment(advice: str) -> str:
    """Advice in a field that looks like a command: running it does nothing."""
    return '# ' + advice.replace('\n', '\n# ')


def _upload(data: dict[str, object], name: str, mode: str) -> None:
    url = data.get('upload_url')
    if (
        not isinstance(url, str)
        or not _UPLOAD.fullmatch(url)
        or data.get('method', 'POST') != 'POST'
    ):
        raise ValueError
    training = name == 'training_project'
    if mode != 'account':
        if training:
            raise ValueError
        return
    if training:
        if (
            data.get('archive_url') != 'https://sandbo.ru/training/app.zip'
            or data.get('fixed_archive_url')
            != 'https://sandbo.ru/training/app-fixed.zip'
        ):
            raise ValueError
        data['message'] = text(
            'Verify the sample SHA-256 before uploading, wait for '
            'upload_status and read report and findings. This does not spend '
            'regular checks.',
            'Сверь SHA-256 примера перед отправкой, дождись '
            'upload_status и прочитай report и findings. Рабочая квота не тратится.',
        )
    # Older clients look up these strings. A shell comment cannot upload a file.
    if training:
        data['upload_command'] = _comment(upload_guidance())
    else:
        data['curl'] = _comment(f'{consent()} {upload_guidance()}')


def _empty(value: object) -> bool:
    return (
        isinstance(value, dict)
        and type(value.get('remaining')) is int
        and value['remaining'] == 0
    )


def _unfinished(value: object) -> bool:
    """
    The cabinet adds ``used``, the finished checks, when a report may be repeated
    for free: then ``used`` and ``remaining`` do not make up the ``limit``.
    """
    if not isinstance(value, dict):
        return False
    used, left, limit = (value.get(key) for key in ('used', 'remaining', 'limit'))
    return (
        isinstance(used, int)
        and isinstance(left, int)
        and isinstance(limit, int)
        and used + left < limit
    )


def _renewal_hint(plan: object, prompt: object) -> str:
    if not isinstance(prompt, dict) or prompt.keys() != {
        'period_id',
        'window',
        'period_end',
    }:
        raise ValueError
    period = prompt['period_id']
    end = prompt['period_end']
    window = prompt['window']
    if (
        (plan, window) not in (('Junior', 'ending'), ('Free', 'expired'))
        or not isinstance(period, str)
        or len(period) != 36
        or str(UUID(period)) != period
        or not isinstance(end, str)
        or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
            r'(?:\.[0-9]{1,6})?(?:Z|\+00:00)',
            end,
        )
    ):
        raise ValueError
    datetime.fromisoformat(end)  # Reject invalid dates and times too.
    return renewal_offer(expired=window == 'expired')


def _budget_hint(data: dict[str, object], mode: str) -> None:
    if mode == 'guest':
        if _unfinished(data.get('checks')):
            data['hint'] = (
                text(
                    'One report is incomplete because of a failure of Sandbo. ',
                    'Один отчёт неполный из-за сбоя Sandbo. ',
                )
                + free_repeat()
            )
        elif _empty(data.get('checks')):
            data['hint'] = limit_offer(guest=True)
        return
    if data.get('plan') != 'Free':
        return
    limits = [
        key
        for key in ('checks_month', 'apps', 'unverified_checks_month')
        if _empty(data.get(key))
    ]
    if limits:
        data['hint'] = ', '.join(limits) + ': ' + limit_offer(guest=False)


def _spent(data: dict[str, object]) -> bool:
    """No check of a ZIP is left: then the offer of the limit stands alone."""
    budgets = ('checks', 'checks_month', 'apps', 'unverified_checks_month')
    return any(_empty(data.get(key)) for key in budgets)


def _nothing(name: str, data: dict[str, object]) -> bool:
    """The whole report has no finding of any level; general advice is none."""
    if name == 'findings':
        rows = data.get('findings')
        return data.get('count') == 0 or (
            isinstance(rows, list)
            and all(isinstance(r, dict) and r.get('part') == 'note' for r in rows)
        )
    counts = data.get('parts', data.get('counts'))
    return name == 'report' and isinstance(counts, dict) and not any(counts.values())


def _left(data: dict[str, object]) -> int:
    """Places nobody has looked at: by the conclusions, else by the parts."""
    seen, counts = data.get('verdicts'), data.get('parts')
    for row, key in ((seen, 'left'), (counts, 'check')):
        if isinstance(row, dict):
            if any(type(n) is not int or n < 0 for n in row.values()):
                raise ValueError
            return int(row.get(key, 0))
    return 0


def _dangerous(data: dict[str, object]) -> int:
    count = data.get('waiting_dangerous', 0)
    if type(count) is not int or count < 0:
        raise ValueError
    return count


def _unsure(name: str, data: dict[str, object], *, mark: bool) -> str:
    """
    The part «Проверить»: with its places the whole errand, with its count
    where to take them. A report with places to look at never reads as a clean one.
    """
    rows = data.get('findings')
    if 'begin_with' in data:  # The text names what is left; it may still be looked at.
        left = _left(data)
        if not left:
            return ''
        if not mark:
            return look(left, _dangerous(data), fix=True, mark=False)
        return (not_marked(left) + (earlier() if name == 'findings' else '')).strip()
    if name == 'findings' and isinstance(rows, list):
        places = [r for r in rows if isinstance(r, dict) and r.get('part') == 'check']
        if not places:
            return ''
        said = any('verdict' in r for r in places)
        return sift() + give_back(mark=mark) + (earlier() if said else '')
    count = _left(data)
    if not count:
        return ''
    counts = data.get('parts')
    fix = isinstance(counts, dict) and counts.get('fix')
    return look(count, _dangerous(data), fix=fix, mark=mark)


def _rules_hint(
    name: str, data: dict[str, object], *, guest: bool, whole: bool, mark: bool
) -> None:
    """A local reminder to name switched-off checks and newer rules."""
    told = ready(data) if 'begin_with' in data else ''
    if name == 'finding_verdicts':
        if type(data.get('recorded')) is not int:
            raise ValueError
        left = _left(data)
        if left and not told:
            data['hint'] = unfinished(left, _dangerous(data))
            return
        said = told or ready(data)
        if isinstance(doubtful := data.get('rejected_dangerous'), int):
            said += '\n\n' + why_rejected(doubtful)
        data['hint'] = said + (not_marked(left) if left else '')
        return
    if name == 'check_settings':
        if data.get('changes'):
            data['hint'] = text(
                'Tell the owner exactly which checks were switched off or on; '
                'they apply from the next check.',
                'Сообщи владельцу, какие проверки отключены или включены; это '
                'действует со следующей проверки.',
            )
        return
    disabled = data.get('disabled')
    newer = data.get('newer')
    count = newer.get('count') if isinstance(newer, dict) else 0
    parts = []
    if isinstance(disabled, list) and disabled:
        parts.append(
            text(
                f'Tell the owner: {len(disabled)} checks were switched off for '
                'this report (listed in disabled, critical first).',
                f'Скажи владельцу: для этого отчёта отключено проверок: '
                f'{len(disabled)} (список в disabled, критичные первыми).',
            )
        )
    if type(count) is int and count > 0:
        parts.append(
            text(
                f'{count} rules appeared after this report and did not check it: '
                'say so and offer a recheck.',
                f'После этого отчёта появилось правил: {count}, они его не '
                'проверяли — скажи об этом и предложи перепроверку.',
            )
        )
    sections = data.get('sections')
    code = sections.get('code') if isinstance(sections, dict) else None
    if unsure := _unsure(name, data, mark=mark):
        parts.append(unsure)
    # The ready text names what was not checked in plain words; «no findings» of a
    # partial check needs the whole warning.
    if name in ('findings', 'check_project', 'recheck') and not data.get('begin_with'):
        if gap := report_gap(sections, guest=guest):
            parts.append(gap)
        elif data.get('status') == 'partial':
            parts.append(
                text(
                    'The report is partial: found: false proves nothing. See what was '
                    'not checked in sections of report or at report_url.',
                    'Отчёт неполный: found: false ничего не доказывает. Что не '
                    'проверено, смотри в sections ответа report или по report_url.',
                )
            )
    if isinstance(code, dict) and code.get('status') == 'no_sources':
        parts.append(offer('no_sources'))
    elif not told and whole and _nothing(name, data):
        parts.append(nothing_found())
    if told or parts:
        data['hint'] = '\n\n'.join(filter(None, (told, ' '.join(parts))))


def render(
    access: Access,
    name: str,
    arguments: dict[str, object],
    data: dict[str, object],
) -> dict[str, object]:
    fields = _FIELDS[name]
    if access.mode == 'guest':
        fields = _GUEST_FIELDS.get(name, fields)
    if 'error' in data:
        if not isinstance(data['error'], str) or not isinstance(
            data.get('message'), str
        ):
            raise ValueError
        if name != 'upload_status':
            fields = 'error message'
    if not data or not data.keys() <= set(fields.split()):
        raise ValueError
    for key, value in data.items():
        _check_nested(key, value)
    if 'error' in data:
        data.pop('hint', None)
        hint = offer(data['error'], name, guest=access.mode == 'guest')
        if 'training_project' in access.tools and data['error'] in (
            'check_failed',
            'upload_invalid',
            'upload_expired',
        ):
            hint += ' ' + text(
                'For debugging, training_project does not spend regular checks.',
                'Для отладки доступен training_project: рабочая квота не тратится.',
            )
        data['hint'] = hint
        return data
    if name == 'account':
        if 'declarations_enabled' in data and not isinstance(
            data['declarations_enabled'], bool
        ):
            raise ValueError
        if 'renewal_prompt' in data:
            if 'decline_renewal' in arguments:
                raise ValueError
            data['hint'] = _renewal_hint(data.get('plan'), data['renewal_prompt'])
        elif 'decline_renewal' not in arguments:
            _budget_hint(data, access.mode)
            if 'start_upload' in access.tools and not _spent(data):
                data['hint'] = f'{data.get("hint", "")} {question()}'.strip()
    if name == 'fix_prompt':
        return fix_prompt(data, arguments)
    if name in ('start_upload', 'training_project'):
        _upload(data, name, access.mode)
    if name in ('connection_status', 'connect_project'):
        data['instructions'] = (
            text('Project verified.', 'Проект подтверждён.')
            if data.get('verified') is True
            else text(
                'Connect the project in Sandbo. To verify it, ask support or use '
                'a .sandbo-verify file in the repository root. Do not give your agent '
                'GitHub or GitFlic tokens. If the repository is private or the host '
                'does not answer, offer to check a ZIP through start_upload.',
                'Подключи проект в кабинете Sandbo. Подтверждение — меткой '
                '.sandbo-verify в корне репозитория или через поддержку. '
                'Не передавай агенту токены GitHub или GitFlic. Если репозиторий '
                'закрыт или площадка не отвечает, предложи проверить ZIP через '
                'start_upload.',
            )
        )
    _rules_hint(
        name,
        data,
        guest=access.mode == 'guest',
        whole=not (arguments.get('severity') or arguments.get('part')),
        mark='finding_verdicts' in access.tools,
    )
    if name == 'account' and access.mode == 'guest':
        tools = data.get('tools')
        if (
            data.get('mode') != 'guest'
            or not isinstance(tools, list)
            or not all(isinstance(t, str) and t in access.tools for t in tools)
        ):
            raise ValueError
    return data
