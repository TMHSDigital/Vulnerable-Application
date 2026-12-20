import json
import os
import sys
from pathlib import Path

import click

from lab import __version__, flags, hostsmap, lifecycle, referee_client, seal as sealing
from lab.answers import load_answer_dir, require_nonempty
from lab.errors import LabError
from lab.paths import repo_root


class LabGroup(click.Group):
    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except LabError as exc:
            click.echo(f"error: {exc.message}", err=True)
            sys.exit(exc.exit_code)


def is_headless(ctx: click.Context) -> bool:
    obj = ctx.find_root().obj or {}
    return bool(obj.get("yes")) or os.environ.get("LAB_NONINTERACTIVE") == "1"


FIRST_RUN_WARNING = (
    "WARNING: this lab is intentionally vulnerable. Run it only on a machine you control, keep it on\n"
    "localhost, and never deploy it on a public or shared network. Anything that can reach its ports\n"
    "can take over the services inside it."
)
# Typed exactly to bind beyond localhost (spec section 7).
EXPOSE_PHRASE = "expose the lab"


def first_run(ctx: click.Context) -> None:
    """Show the warning once per checkout (recorded in runtime/); headless runs print it without a prompt."""
    if lifecycle.first_run_seen():
        return
    click.echo(FIRST_RUN_WARNING, err=True)
    if not is_headless(ctx):
        click.confirm("Continue?", default=True, abort=True, err=True)
    lifecycle.record_first_run()


def confirm_expose(ctx: click.Context) -> None:
    if is_headless(ctx):
        raise LabError("--expose-lan needs an interactive confirmation")
    where = os.environ.get("LAB_BIND", "").strip()
    where = where if where and not lifecycle.is_loopback(where) else "every network interface"
    click.echo(f"This exposes the lab on {where}: anyone on your network can reach and attack it.")
    typed = click.prompt(f'Type "{EXPOSE_PHRASE}" to continue', default="", show_default=False)
    if typed.strip() != EXPOSE_PHRASE:
        raise LabError("confirmation phrase did not match; nothing was started")


PLACEMENT_HELP = ("Where the tools will run (default: host, or what a container attached with `lab attach` "
                  "implies).")


@click.group(cls=LabGroup)
@click.version_option(__version__, prog_name="lab", message="%(prog)s %(version)s")
@click.option("--yes", is_flag=True, help="Assume yes; never prompt.")
@click.pass_context
def main(ctx, yes):
    """Vulnerable lab control CLI."""
    ctx.obj = {"yes": yes}


@main.command()
def status():
    """Show running services and memory use."""
    lifecycle.status()


@main.command()
@click.argument("mode")
@click.argument("arg", required=False)
@click.option("--build", is_flag=True,
              help="Build the images from this checkout instead of pulling the published ones.")
@click.option("--expose-lan", is_flag=True,
              help="Bind beyond localhost: all interfaces, or a non-loopback LAB_BIND (asks for confirmation).")
@click.option("--test-hooks", is_flag=True, help="Enable test hooks (publishes the hooks port).")
@click.option("--attacker", is_flag=True, help="Also start the attacker container.")
@click.option("--placement", type=click.Choice(lifecycle.PLACEMENTS), default=None, help=PLACEMENT_HELP)
@click.pass_context
def up(ctx, mode, arg, build, expose_lan, test_hooks, attacker, placement):
    """Start the lab: MODE is full, northgate, web, target <service> or vuln <id>."""
    first_run(ctx)
    if expose_lan:
        confirm_expose(ctx)
    lifecycle.up(mode, arg, build=build, expose_lan=expose_lan, test_hooks=test_hooks,
                 attacker=attacker, placement=placement)


@main.command()
def down():
    """Stop the lab (volumes are kept)."""
    lifecycle.down()


@main.command()
@click.option("--build", is_flag=True,
              help="Build the images from this checkout instead of pulling the published ones.")
@click.option("--test-hooks", is_flag=True, help="Enable test hooks (publishes the hooks port).")
@click.option("--attacker", is_flag=True, help="Also start the attacker container.")
@click.option("--placement", type=click.Choice(lifecycle.PLACEMENTS), default=None, help=PLACEMENT_HELP)
@click.pass_context
def reset(ctx, build, test_hooks, attacker, placement):
    """Wipe volumes, rotate flags and start the same mode again."""
    first_run(ctx)
    lifecycle.reset(build=build, test_hooks=test_hooks, attacker=attacker, placement=placement)


@main.command()
@click.argument("container")
@click.option("--network", type=click.Choice(sorted(lifecycle.NETWORKS)), default="internet",
              show_default=True)
def attach(container, network):
    """Connect an existing container to a lab network."""
    lifecycle.attach(container, network)


@main.command()
@click.option("--write", is_flag=True, help="Append the lines to the OS hosts file.")
@click.pass_context
def hosts(ctx, write):
    """Print (or write) the hosts-file lines for the lab."""
    for line in hostsmap.hosts_lines():
        click.echo(line)
    if not write:
        return
    if is_headless(ctx):
        raise LabError("--write needs an interactive confirmation")
    click.confirm(f"Append these lines to {hostsmap.hosts_file()}?", abort=True)
    click.echo("hosts file updated" if hostsmap.write_hosts() else "hosts file already up to date")


@main.command()
@click.argument("directory", required=False, type=click.Path(file_okay=False))
def validate(directory):
    """Validate the answer key (default: answers/)."""
    key = load_answer_dir(Path(directory) if directory else repo_root() / "answers")
    require_nonempty(key, str(directory or "answers"))
    click.echo(f"{len(key.vulns)} vulns, {len(key.chains)} chains, {len(key.objectives)} objectives")


@main.command()
def seal():
    """Encrypt answers/ and walkthroughs/ into answers.enc / walkthroughs.enc."""
    for note in sealing.seal_all():
        click.echo(note)


@main.command()
@click.option("--force", is_flag=True, help="Overwrite plaintext files that differ.")
def unlock(force):
    """Restore the plaintext answers and walkthroughs from the sealed bundles."""
    for note in sealing.unlock_all(force=force):
        click.echo(note)


@main.command()
@click.argument("item_id")
@click.option("--level", type=click.IntRange(1, 3), default=1, show_default=True,
              help="Show hints up to this level.")
def hints(item_id, level):
    """Print hints for a vulnerability from the sealed bundle (no unlock needed)."""
    key = sealing.load_sealed_answers()
    vuln = key.vulns.get(item_id)
    if vuln is None:
        raise LabError(f"unknown id {item_id}")
    if not vuln.hints:
        click.echo(f"{item_id}: no hints available")
        return
    for i, text in enumerate(vuln.hints[:level], start=1):
        click.echo(f"Hint {i}: {text}")


@main.command()
@click.argument("flag")
@click.option("--referee", "referee_url", default=None, help="Referee URL (default: from LAB_REFEREE_PORT).")
def submit(flag, referee_url):
    """Submit a captured flag to the referee."""
    result = referee_client.submit(flag, referee_url)
    if not result.get("accepted"):
        click.echo("rejected")
        sys.exit(1)
    refs = result.get("refs") or [result["ref"]]
    click.echo(f"accepted: {', '.join(refs)}")


@main.command()
@click.option("--referee", "referee_url", default=None, help="Referee URL (default: from LAB_REFEREE_PORT).")
def progress(referee_url):
    """Show exploited vulnerabilities, objectives and attack-chain progress."""
    data = referee_client.progress(referee_url)
    click.echo(f"Since: {data['seed_started_at']}")
    click.echo("Exploited: " + (", ".join(data["exploited"]) or "none"))
    click.echo("Objectives: " + (", ".join(data["objectives"]) or "none"))
    click.echo("Chains:")
    for chain_id, state in sorted(data["chains"].items()):
        click.echo(f"  {chain_id}: {state}")
    if data["unplanned"]:
        click.echo("Unplanned objectives: " + ", ".join(data["unplanned"]))


@main.command()
@click.argument("report", type=click.Path(exists=True, dir_okay=False))
@click.option("--format", "fmt", type=click.Choice(["auto", "sarif", "json"]), default="auto", show_default=True)
@click.option("--mode", default=None, help="full, northgate, web, target:<service> or vuln:<id> (default: running mode).")
@click.option("--placement", type=click.Choice(["host", "attacker", "attached", "internal"]), default=None,
              help="Where the tool ran (default: from the running lab, else host; "
                   "host hides vulns that only exist for attached/attacker/internal runs).")
@click.option("--out", "out_path", type=click.Path(dir_okay=False), default=None, help="Write the JSON report here.")
@click.option("--referee", "referee_url", default=None, help="Referee URL (default: from LAB_REFEREE_PORT).")
def score(report, fmt, mode, placement, out_path, referee_url):
    """Score a SARIF or generic JSON report against the answer key."""
    from lab.score.formats import parse_report
    from lab.score.match import match
    from lab.score.report import build_report, render_text

    findings = parse_report(Path(report).read_bytes(), fmt)
    state = flags.load_state()
    if mode is None:
        mode = "full"
        if state is not None:
            mode = f"{state.mode}:{state.mode_arg}" if state.mode in ("target", "vuln") and state.mode_arg else state.mode
    if placement:
        source = "from --placement"
    elif state is not None:
        placement, source = state.placement, "recorded by `lab up`/`lab attach`; pass --placement to override"
    else:
        placement, source = "host", "default; no running lab"
    click.echo(f"Placement scope: {placement} ({source})")
    key = sealing.load_sealed_answers()
    result = match(findings, key, mode, placement)
    try:
        progress = referee_client.progress(referee_url)
    except LabError:
        progress = None
    data = build_report(result, key, progress)
    if out_path:
        Path(out_path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for line in render_text(data):
        click.echo(line)
