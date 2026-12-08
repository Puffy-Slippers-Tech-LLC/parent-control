"""COPR v3 submission and public repository verification, one build per Fedora chroot."""
from __future__ import annotations

import base64
import configparser
import gzip
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import stat
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET

from . import source
from tools import build_targets

BASE = 'https://copr.fedorainfracloud.org'
API = BASE + '/api_3'
AUTH_CHECK = '/auth-check'
SCM_SUBMISSION = '/build/create/scm'
OWNER = source.OWNER
PROJECT = source.PACKAGE
GIT_URL = source.ORIGIN.replace('git@github.com:', 'https://github.com/')
PENDING = {'pending', 'starting', 'importing', 'waiting', 'running', 'forked'}
FAILED = {'failed', 'canceled', 'cancelled', 'unknown', 'skipped'}
ATTEMPT_PHASES = {'upload-started', 'submitted', 'rejected', 'published'}
REPOSITORY_HOSTS = {'download.copr.fedorainfracloud.org', 'copr-be.cloud.fedoraproject.org'}
REDIRECT_PATHS = {
    **dict.fromkeys(REPOSITORY_HOSTS, '/results/'),
    'packages.redhat.com': '/api/pulp-content/public-copr/',
    'copr-pulp-prod.s3.amazonaws.com': '/artifact/',
}


def chroot_name(target):
    return f'fedora-{target.version}-{target.architecture}'


def chroots():
    return {chroot_name(target): target for target in build_targets.configured(Path(__file__).resolve().parents[2])
            if target.package_format == 'rpm'}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # In particular, never forward the API token to a redirected endpoint.
        return None


class RepositoryRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination = urlsplit(newurl)
        prefix = REDIRECT_PATHS.get(destination.netloc)
        if (req.get_method() == 'GET' and not req.has_header('Authorization')
                and destination.scheme == 'https' and prefix and destination.path.startswith(prefix)):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def read(url, *, data=None, authorization=None):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.netloc not in REPOSITORY_HOSTS | {'copr.fedorainfracloud.org'}:
        raise ValueError('unexpected COPR publication URL')
    authenticated_url = API + (AUTH_CHECK if data is None else SCM_SUBMISSION)
    if authorization and url != authenticated_url:
        raise ValueError('unexpected authenticated COPR endpoint')
    headers = {'Cache-Control': 'no-cache'}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    if authorization:
        headers['Authorization'] = authorization
    request = Request(url, data=data, headers=headers)
    redirect = (RepositoryRedirect() if parsed.netloc in REPOSITORY_HOSTS
                and data is None and authorization is None else NoRedirect())
    try:
        with build_opener(redirect).open(request, timeout=30) as response:
            return response.read()
    except HTTPException as error:
        raise URLError(type(error).__name__) from None


def api(endpoint, *, authorization=None, **params):
    query = '?' + urlencode(params) if params else ''
    result = json.loads(read(API + endpoint + query, authorization=authorization))
    if not isinstance(result, dict) or 'error' in result:
        raise ValueError('COPR returned an invalid API result')
    return result


def project():
    result = api('/project', ownername=OWNER, projectname=PROJECT)
    if (result.get('ownername'), result.get('name')) != (OWNER, PROJECT):
        raise ValueError('COPR project identity mismatch')
    if set(result['chroot_repos']) != set(chroots()):
        raise ValueError('COPR project chroots must match configured RPM build targets')
    return result


def builds():
    # Include unidentified source builds: filtering by package name would hide
    # an in-flight source generation and could cause a duplicate submission.
    result, seen, offset = [], set(), 0
    while True:
        page = api('/build/list', ownername=OWNER, projectname=PROJECT,
                   limit=100, offset=offset, order='id', order_type='DESC')['items']
        if not page:
            return result
        for item in page:
            if item['id'] in seen:
                raise ValueError('COPR build listing changed during pagination; retry status')
            seen.add(item['id'])
            result.append(item)
        offset += len(page)


def credentials():
    path = Path.home() / '.config/copr'
    # Open without following a link; check the opened file rather than a prior
    # pathname stat. Secrets are never passed through command arguments/logs.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, encoding='utf-8') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077):
            raise ValueError('COPR credentials must be caller-owned and private; chmod 600 ~/.config/copr')
        config = configparser.ConfigParser(interpolation=None)
        try:
            config.read_file(stream)
            values = config['copr-cli']
            if values.get('copr_url', BASE).rstrip('/') != BASE:
                raise ValueError('COPR credentials must select the public Fedora COPR service')
            login, token = values['login'].strip(), values['token'].strip()
            if not login or not token or ':' in login or any(c in login + token for c in '\r\n'):
                raise ValueError('COPR credentials are incomplete')
        except (configparser.Error, KeyError):
            raise ValueError('invalid COPR credential configuration') from None
    return 'Basic ' + base64.b64encode((login + ':' + token).encode()).decode()


def authorized_builder():
    """Return the credentials after COPR confirms the caller can submit builds."""
    try:
        authorization = credentials()
    except FileNotFoundError:
        raise ValueError('COPR credential file is missing; configure ~/.config/copr') from None
    try:
        account = api(AUTH_CHECK, authorization=authorization).get('name')
        if not isinstance(account, str) or not account:
            raise ValueError('COPR authentication did not identify the publishing account')
        identity = (account, OWNER, PROJECT)
        path = '/'.join(quote(value, safe='') for value in identity)
        permission = api('/project/permissions/can_build_in/' + path)
    except HTTPError as error:
        error.close()
        if error.code in (401, 403):
            raise ValueError('COPR rejected the account preflight; check the credentials in ~/.config/copr') from None
        raise ValueError(f'COPR account preflight failed (HTTP {error.code})') from None
    except (URLError, TimeoutError, ConnectionError):
        raise ValueError('COPR account preflight could not reach the service') from None
    if tuple(permission.get(key) for key in ('who', 'ownername', 'projectname')) != identity:
        raise ValueError('COPR returned a mismatched build permission identity')
    if permission.get('can_build_in') is not True:
        raise ValueError(f'the authenticated COPR account cannot build in {OWNER}/{PROJECT}')
    return authorization


def submit(revision, authorization, target):
    if not re.fullmatch(r'[0-9a-f]{40}', revision):
        raise ValueError('COPR source must be pinned to an exact Git commit')
    # COPR validates nonempty spec paths as .spec files. The make_srpm
    # recipe renders its own spec from the template in the signed source.
    # One build per chroot: a failure in one never fails the other's build.
    data = dict(ownername=OWNER, projectname=PROJECT, clone_url=GIT_URL, committish=revision,
        subdirectory='', scm_type='git',
        source_build_method='make_srpm', chroots=[chroot_name(target)], enable_net=False)
    return json.loads(read(API + SCM_SUBMISSION, data=json.dumps(data).encode(),
                           authorization=authorization))


def built_packages(build_id, product, targets):
    result = api('/build/built-packages/' + str(build_id))
    return {
        chroot: {(str(item.get('epoch') or 0), item['release'])
                 for item in result.get(chroot, {}).get('packages', [])
                 if (item['name'], item['version'], item['arch']) == (source.PACKAGE, product, target.architecture)
                 and item['release'].endswith(target.dist)}
        for chroot, target in targets.items()
    }


def indexed_package(product, build_id, repository, target, expected, *, pulp):
    """Require the selected build's RPM in repodata and verify its download."""
    repository = repository.rstrip('/') + '/'
    repomd = ET.fromstring(read(repository + 'repodata/repomd.xml'))
    ns = {'r': 'http://linux.duke.edu/metadata/repo'}
    primary = repomd.find("r:data[@type='primary']", ns)
    if primary is None:
        raise ValueError('COPR repository has no primary metadata')
    location = primary.find('r:location', ns).attrib['href']
    packed = read(urljoin(repository, location))
    checksum = primary.find('r:checksum', ns)
    if checksum.attrib['type'] != 'sha256' or hashlib.sha256(packed).hexdigest() != checksum.text:
        raise ValueError('COPR primary metadata checksum mismatch')
    metadata = ET.fromstring(gzip.decompress(packed) if location.endswith('.gz') else packed)
    ns = {'p': 'http://linux.duke.edu/metadata/common'}
    for package in metadata.findall('p:package', ns):
        version = package.find('p:version', ns).attrib
        if (package.findtext('p:name', namespaces=ns), version['ver'],
                package.findtext('p:arch', namespaces=ns)) != (source.PACKAGE, product, target.architecture):
            continue
        if (version.get('epoch', '0'), version['rel']) not in expected:
            continue
        href = package.find('p:location', ns).attrib['href']
        if pulp:
            filename = f"{source.PACKAGE}-{product}-{version['rel']}.{target.architecture}.rpm"
            belongs_to_build = href == f'Packages/{source.PACKAGE[0]}/{filename}'
        else:
            # Legacy repository entries include the build ID, sometimes zero padded.
            belongs_to_build = any(re.fullmatch(r'0*' + str(build_id) + '-' + re.escape(source.PACKAGE), part)
                                   for part in urlsplit(href).path.split('/'))
        if not belongs_to_build:
            continue
        payload = read(urljoin(repository, href))
        checksum = package.find('p:checksum', ns)
        size = int(package.find('p:size', ns).attrib['package'])
        if (checksum.attrib['type'] != 'sha256' or len(payload) != size
                or hashlib.sha256(payload).hexdigest() != checksum.text):
            raise ValueError('COPR RPM checksum mismatch')
        return True
    return False


def source_matches(build_id, revision):
    configuration = api('/build/source-build-config/' + str(build_id))
    scm = configuration.get('source_dict') or {}
    return (configuration.get('source_type') == 'scm'
            and scm.get('type') == 'git' and scm.get('clone_url') == GIT_URL
            and scm.get('committish') == revision and scm.get('subdirectory') == ''
            and scm.get('spec') in (None, '', 'rpm/oh-no-parent-control.spec.in')
            and scm.get('srpm_build_method') == 'make_srpm')


def status(product, record, target, *, retry_rejected=False):
    """Status of one chroot's release; other chroots' builds never affect it."""
    configuration = project()
    targets = {chroot_name(target): target}
    candidates = []
    listed = builds()
    unresolved = set(record.get('unidentified_ids', []))
    for build in listed:
        if (build['ownername'], build['projectname']) != (OWNER, PROJECT):
            raise ValueError('COPR build identity mismatch')
        if chroot_name(target) not in build['chroots']:
            continue
        package = build.get('source_package') or {}
        name, version = package.get('name'), package.get('version')
        matches_product = name == source.PACKAGE and version and version.split('-')[0] == product
        if name and version:
            unresolved.discard(build['id'])
        if (record.get('revision') and not record.get('build_id')
                and (matches_product or (not version and name in (None, source.PACKAGE)))):
            # A lost POST response can still be reconciled before RPM metadata
            # exists, including a source-generation failure. Bind exact inputs.
            if source_matches(build['id'], record['revision']):
                record['build_id'] = build['id']
            unresolved.discard(build['id'])
            if not retry_rejected and not matches_product and build['id'] != record.get('build_id'):
                continue
        if build['id'] == record.get('build_id'):
            if name not in (None, source.PACKAGE) or (version and version.split('-')[0] != product):
                raise ValueError('recorded COPR build has a different package or version')
            candidates.append(build)
        elif matches_product:
            candidates.append(build)
        elif build['state'] not in FAILED | {'succeeded'} and (not name or (name == source.PACKAGE and not version)):
            unresolved.add(build['id'])
    record['unidentified_ids'] = sorted(unresolved)
    successful = {}
    # A published product wins over a later pending/failed rebuild. Until that
    # is proven, keep following the retained submission rather than retarget it.
    ready = sorted((build for build in candidates if build['state'] == 'succeeded'),
                   key=lambda build: build['id'], reverse=True)
    pulp = configuration.get('storage') == 'pulp'
    # Pulp indexes only RPM identities. Its compatibility redirects also discard
    # the build ID, so only identities unique to one build can prove publication.
    pulp_packages = {build['id']: built_packages(build['id'], product, targets)
                     for build in candidates} if pulp and ready else {}
    for build in ready:
        build_id = build['id']
        packages = pulp_packages[build_id] if pulp else built_packages(build_id, product, targets)
        if not all(packages.values()):
            successful[build_id] = 'COPR build has no matching product RPM'
            continue
        if pulp:
            competing = [items for other_id, items in pulp_packages.items() if other_id != build_id]
            packages = {chroot: identities.difference(*(other[chroot] for other in competing))
                        for chroot, identities in packages.items()}
            if not all(packages.values()):
                successful[build_id] = 'COPR Pulp index cannot distinguish builds with the same RPM identity'
                continue
        try:
            if all(indexed_package(product, build_id, configuration['chroot_repos'][chroot],
                                   target, packages[chroot], pulp=pulp)
                   for chroot, target in targets.items()):
                record['published_build_id'] = build_id
                return 'published', 'repository metadata and RPM checksum verified'
        except HTTPError as error:
            if error.code != 404:
                raise
            error.close()
        successful[build_id] = None
    recorded = next((item for item in candidates if item['id'] == record.get('build_id')), None)
    if record.get('build_id') and recorded is None:
        return 'uncertain', 'recorded COPR build is missing; submission blocked'
    if record.get('phase') == 'rejected' and recorded is None and not retry_rejected:
        code = record['http_status']
        action = ('after correcting the request, use tools/publish.py --retry-rejected-rpm'
                  if code == 400 else 'inspect credentials and project settings')
        raise ValueError(f'COPR rejected the submission (HTTP {code}); {action}')
    if record.get('revision') and not record.get('build_id') and not retry_rejected:
        return 'uncertain', 'recorded COPR source is not listed; monitoring without resubmitting'
    if candidates:
        if retry_rejected and recorded is None:
            return 'uncertain', 'COPR lists a build for this version with different source; submission blocked'
        build = recorded or max(candidates, key=lambda item: item['id'])
        record['build_id'] = build['id']
        if build['state'] in FAILED:
            raise ValueError(f'COPR build {build["id"]} failed; inspect the project before retrying')
        if build['state'] == 'succeeded':
            if successful[build['id']]:
                raise ValueError(successful[build['id']])
            return 'pending', 'build succeeded; waiting for repository publication'
        if build['state'] not in PENDING:
            raise ValueError('unrecognized COPR build state; inspect the project')
        return 'pending', f'build {build["id"]} is {build["state"]}'
    if unresolved:
        return 'uncertain', 'an unidentified COPR source build is in progress; submission blocked'
    if record.get('phase') in ATTEMPT_PHASES and not retry_rejected:
        return 'uncertain', 'recorded submission is not listed; monitoring without resubmitting'
    return 'absent', 'no submission for this product version'
