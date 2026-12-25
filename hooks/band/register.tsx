import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Band, NextSteps } from '../../types'
import {
  assessed, baseName, describeAttention, describeMeter, describeStep, errorCode, gapTrend, parseCandidates, parseScores, parseSteps,
  runCounts, SCORE_NOTICE, statusWord, summarize, unblocks, words,
} from './summary'

const LEVELS = ['lite', 'full', 'strict', 'off']
const MAX_BUNDLE_BYTES = 16 * 1024 * 1024 // models.MAX_BUNDLE_BYTES, as the session hook reads.
const READ_BYTES = 4 * 1024 * 1024
const PROJECT_ID = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/
const EMPTY: Band = { isActive: false, level: 'full', stateDir: '', run: null, problem: null }
// Shape tags decline values an earlier version stored, which outlive a reload.
const band = atom({ plugin: 'eu-compliance-guard', key: 'band' } as const, EMPTY, { shape: 'band-3' })
const isFolded = atom({ plugin: 'eu-compliance-guard', key: 'isFolded' } as const, false)
const lastView = atom({ plugin: 'eu-compliance-guard', key: 'lastView' } as const, null)
const nextSteps = atom({ plugin: 'eu-compliance-guard', key: 'next' } as const, null as NextSteps | null, { shape: 'next-5' })
// Run directories being ranked now, so turns that end while the CLI runs start no second process.
const ranking = new Set<string>()
const PANE = 'eucg-panel'
const PANE_TITLE = 'EU Compliance Guard'
const PANEL_NOTICE = 'Recorded review work, not a compliance verdict or legal advice'
const SHOWN_QUESTIONS = 12

// The same default level the SessionStart hook reads: EUCG_DEFAULT_MODE, then the config file.
async function readLevel($: EngineInterface, home: string): Promise<string> {
  let level = ((await $.env.get('EUCG_DEFAULT_MODE')) ?? '').trim().toLowerCase()
  if (level === '') {
    const config = `${(await $.env.get('XDG_CONFIG_HOME')) || `${home}/.config`}/eu-compliance-guard/config.json`
    try {
      const parsed = JSON.parse(await $.fs.read(config))
      level = typeof parsed?.defaultMode === 'string' ? parsed.defaultMode.toLowerCase() : ''
    } catch {
      level = ''
    }
  }
  return LEVELS.includes(level) ? level : 'full'
}

// The declared project_id keys run storage, exactly as `eu-compliance-guard state-dir` and the session hook do.
async function declaredProject($: EngineInterface, project: string): Promise<string | null> {
  try {
    const value = JSON.parse(await $.fs.read(`${project}/.eu-compliance-guard/declarations.json`))?.project_id
    return typeof value === 'string' && PROJECT_ID.test(value) ? value : null
  } catch {
    return null
  }
}

type StoredRun = { dir: string; name: string; completedMs: number; bundleBytes: number }

// The two runs completed last, newest first: the marker written last, then the later name, as `next` and the
// session hook order them. A listing gives a directory no time, so the marker's own time is read.
async function completedRuns($: EngineInterface, stateDir: string): Promise<StoredRun[]> {
  const folders = (await $.fs.list(stateDir).catch(() => []))
    .filter(entry => entry.kind === 'dir' && !entry.isLink && entry.name.startsWith('run-'))
  const runs = await Promise.all(folders.map(async ({ name }) => {
    const files = await $.fs.list(`${stateDir}/${name}`).catch(() => [])
    const marker = files.find(file => file.name === 'complete.json' && file.kind === 'file')
    const bundle = files.find(file => file.name === 'bundle.json' && file.kind === 'file')
    return marker === undefined ? null
      : { dir: `${stateDir}/${name}`, name, completedMs: marker.mtimeMs, bundleBytes: bundle?.size ?? 0 }
  }))
  return runs.filter(run => run !== null)
    .sort((a, b) => b.completedMs - a.completedMs || (a.name < b.name ? 1 : -1))
    .slice(0, 2)
}

// The bundle's text, '' when it cannot be read or is over the size a run may have. One read answers
// at most 4 MiB, so a larger bundle is read in ranges, as bytes: a text range could cut a character.
async function readBundle($: EngineInterface, run: StoredRun): Promise<string> {
  if (run.bundleBytes > MAX_BUNDLE_BYTES) return ''
  if (run.bundleBytes <= READ_BYTES) return $.fs.read(`${run.dir}/bundle.json`).catch(() => '')
  const bytes = new Uint8Array(run.bundleBytes)
  try {
    for (let offset = 0; offset < bytes.length; offset += READ_BYTES) {
      const length = Math.min(READ_BYTES, bytes.length - offset)
      const { base64 } = await $.fs.read(`${run.dir}/bundle.json`, { as: 'bytes', offset, length })
      bytes.set(Uint8Array.fromBase64(base64), offset)
    }
  } catch {
    return ''
  }
  return new TextDecoder().decode(bytes)
}

// An empty or relative XDG_STATE_HOME counts as unset (XDG Base Directory spec), as in the session hook and the CLI.
// `rerank` (Refresh, /eucg-panel) retries a ranking that failed for the newest run.
async function refresh($: EngineInterface, rerank = false): Promise<void> {
  const home = (await $.env.get('HOME')) ?? ''
  // The session's project root, like the hook's CLAUDE_PROJECT_DIR; a worktree is its own project.
  const project = await $.session.root()
  const level = await readLevel($, home)
  const entries = await $.fs.list(project).catch(() => [])
  const isActive = level !== 'off' && entries.some(entry => entry.name === '.eu-compliance-guard' && entry.kind === 'dir')
  const identity = isActive ? await declaredProject($, project) : null
  const configured = (await $.env.get('XDG_STATE_HOME')) ?? ''
  const stateHome = configured.startsWith('/') ? configured : `${home}/.local/state`
  const stateDir = identity ? `${stateHome}/eu-compliance-guard/${identity}` : ''
  let run: Band['run'] = null
  let problem = null
  let previousGaps: number | null = null
  let previousDir: string | null = null
  const [newest, older] = identity === null ? [] : await completedRuns($, stateDir)
  if (newest !== undefined) {
    run = summarize(newest.dir, await readBundle($, newest))
    if (run === null) problem = 'The latest run could not be summarized'
    else if (run.projectId !== identity) {
      run = null
      problem = 'The latest run belongs to another project'
    }
  }
  if (run !== null && older !== undefined) {
    // The run before the newest, for progress since then.
    const previous = summarize(older.dir, await readBundle($, older))
    if (previous?.projectId === identity) {
      previousGaps = previous.gaps
      previousDir = older.dir
    }
  }
  await update($, band, () => ({ isActive, level, stateDir, run, problem, previousGaps, previousDir }))
  // Scored once per run, in the background, so a slow interpreter start never holds the session.
  const ranked = run === null ? null : await read($, nextSteps)
  if (run !== null && (ranked?.dir !== run.dir || (rerank && (ranked.steps === null || ranked.scores === null)))) {
    void rankScore($, run.dir, previousDir)
  }
}

// Runs the plugin's own CLI: uv with the locked environment when available, else python3 on PYTHONPATH.
// -P keeps the session's directory off sys.path, so a project's own package cannot stand in for the CLI.
async function cli($: EngineInterface, args: string[], timeoutMs = 120_000) {
  const root = $.plugin.root
  const hasUv = await $.process.run(['uv', '--version']).then(r => r.exitCode === 0).catch(() => false)
  const argv = hasUv
    ? ['uv', 'run', '--project', root, '--locked', '--no-dev', 'python', '-P', '-m', 'eu_compliance_guard', ...args]
    : ['python3', '-P', '-m', 'eu_compliance_guard', ...args]
  return $.process.run(argv, { timeoutMs, ...(hasUv ? {} : { env: { PYTHONPATH: root } }) }).catch(() => undefined)
}

// The CLI refuses symlinked path components; a home folder may be one (for example /home -> /var/home).
async function resolve($: EngineInterface, linked: string) {
  const resolved = await $.process.run(['realpath', '--', linked]).catch(() => undefined)
  return resolved?.exitCode === 0 && resolved.stdout.trim() !== '' ? resolved.stdout.trim() : linked
}

// Ranks and scores a run once (`score --json` carries both): a failure is stored for that run too,
// so it is not retried on every turn. Against the previous run only for its display-only deltas.
async function rankScore($: EngineInterface, dir: string, previousDir: string | null) {
  if (ranking.has(dir)) return
  ranking.add(dir)
  try {
    const against = previousDir === null ? [] : ['--against', await resolve($, previousDir)]
    const result = await cli($, ['score', '--run', await resolve($, dir), '--json', '--top', '3', ...against], 60_000)
    const ok = result?.exitCode === 0
    // Each open fact's best code line, for the panel; the CLI validates nothing here, the parser does.
    const project = await $.session.root()
    const grounded = await cli($, ['ground', '--input', await resolve($, `${project}/.eu-compliance-guard/declarations.json`),
      '--json', '--top', '1'], 60_000)
    const candidates = grounded?.exitCode === 0 ? parseCandidates(grounded.stdout) : null
    const ranked = { dir, steps: (ok ? parseSteps(dir, result.stdout)?.steps : null) ?? null, scores: ok ? parseScores(result.stdout) : null,
      candidates }
    // A slow ranking of an older run never replaces the newest run's.
    if ((await read($, band))?.run?.dir === dir) await update($, nextSteps, () => ranked)
  } finally {
    ranking.delete(dir)
  }
}

// Plugin skills may be listed bare or under the plugin's namespace.
async function runSkill($: EngineInterface, name: string, args = '') {
  const commands = await $.command.list()
  const found = commands.find(command => command.name === name || command.name.endsWith(`:${name}`))
  if (found === undefined) {
    $.ui.toast(`EU Compliance Guard: /${name} is not available in this session`)
    return
  }
  await $.command.run({ command: found.name, args })
}

// Writes the run's HTML view with the plugin's own CLI and opens it in the default browser.
// The dashboard is one static page the CLI writes beside the report and opens in the browser, like the report.
async function openReport($: EngineInterface, linked: string, dashboard = false) {
  const result = await cli($, ['view', '--run', await resolve($, linked), ...(dashboard ? ['--dashboard'] : []), '--open'])
  const path = result?.exitCode === 0 ? result.stdout.trim().split('\n').pop() ?? '' : ''
  if (path === '') {
    // stderr carries only the CLI's fixed safe code.
    const code = errorCode(result?.stderr) ?? 'view-failed'
    $.ui.toast(`EU Compliance Guard: report view failed (${code})`)
    return
  }
  if (!dashboard) await update($, lastView, () => path)
  const what = dashboard ? 'Dashboard' : 'Report'
  $.ui.toast(result?.stderr.includes('no-browser') ? `${what} written: ${path}` : `${what} opened in your browser`)
}

// The project graph is one static page in the state folder, written from the checked-out code.
async function openGraph($: EngineInterface) {
  const project = await $.session.root()
  const declarations = await resolve($, `${project}/.eu-compliance-guard/declarations.json`)
  const result = await cli($, ['graph', '--input', declarations, '--view', '--open'])
  const path = result?.exitCode === 0 ? result.stdout.trim().split('\n').pop() ?? '' : ''
  if (path === '') {
    $.ui.toast(`EU Compliance Guard: graph view failed (${errorCode(result?.stderr) ?? 'graph-failed'})`)
    return
  }
  $.ui.toast(result?.stderr.includes('no-browser') ? `Graph written: ${path}` : 'Graph opened in your browser')
}

async function openPanel($: EngineInterface) {
  const { isPlaced } = await $.ui.open({ id: PANE, title: PANE_TITLE })
  if (!isPlaced) $.ui.toast('EU Compliance Guard: this surface cannot show the panel now')
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({ name: 'eucg-panel', description: 'Show the latest EU Compliance Guard run in a side panel' })
    await refresh($)
    return started
  })

  on('command.run', { command: 'eucg-panel' }, async $ => {
    await refresh($, true)
    const { isPlaced } = await $.ui.open({ id: PANE, title: PANE_TITLE })
    return { text: isPlaced ? 'EU Compliance Guard panel opened.' : 'This surface cannot show the panel now.' }
  })

  // The panel: the band's run plus ranked steps, owner questions, gaps by area and progress, all fixed-format.
  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Button, Link, Text } = $.ui.resolve(e)
    const b = { ...EMPTY, ...(await read($, band)) }
    const run = b.run
    const audit = (isMain: boolean) => (
      <Button key="audit" label="Run an audit" variant={isMain ? 'primary' : undefined} hotkey="a" onPress={() => runSkill($, 'eucg-audit')} />
    )
    const review = <Button key="review" label="Review the diff" hotkey="r" onPress={() => runSkill($, 'eucg-review')} />
    const help = <Button key="help" label="Help" hotkey="h" onPress={() => runSkill($, 'eucg-help')} />
    if (!b.isActive) {
      return (
        <Text dimColor>{b.level === 'off' ? 'The default level is off; resume with /eucg.'
          : 'No .eu-compliance-guard/ declarations in this project.'}</Text>
      )
    }
    if (run === null) {
      return (
        <Box flexDirection="column" gap={1}>
          <Text>{b.problem ?? 'No completed run yet'}</Text>
          <Box flexDirection="row" flexWrap="wrap" gap={1}>{audit(true)}{review}{help}</Box>
          <Text dimColor>{PANEL_NOTICE}</Text>
        </Box>
      )
    }
    const stored = await read($, nextSteps)
    const ranked = stored?.dir === run.dir ? stored : null
    const steps = ranked?.steps ?? null
    const scores = ranked?.scores ?? null
    const trend = gapTrend(run.gaps, b.previousGaps ?? null)
    const questions = run.questions.slice(0, SHOWN_QUESTIONS)
    const codeLine = (fact: string) => ranked?.candidates?.find(candidate => candidate.fact === fact)?.location
    const view = await read($, lastView)
    // A view written for an older run must not stand for the run the panel shows.
    const viewForRun = view?.endsWith(`/views/${baseName(run.dir)}.html`) ? view : null
    const heading = (text: string) => <Text weight="semibold">{text}</Text>
    // A register line: the figure right-aligned in a margin column, then the entry and its detail.
    const entry = (figure: string, text: string, detail = '') => (
      <Box flexDirection="row" gap={2}>
        <Box width={4} flexShrink={0} justifyContent="flex-end"><Text tabular>{figure}</Text></Box>
        <Text>{text}{detail === '' ? null : <Text dimColor>{`, ${detail}`}</Text>}</Text>
      </Box>
    )
    const meterRow = ({ points, label, detail }: { points: string; label: string; detail: string }) => (
      <Box flexDirection="row" gap={2}>
        <Box width={4} flexShrink={0} justifyContent="flex-end"><Text tabular>{points}</Text></Box>
        <Box width={10} flexShrink={0}><Text>{label}</Text></Box>
        <Text dimColor>{detail}</Text>
      </Box>
    )
    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Box flexDirection="row" flexWrap="wrap" columnGap={2}>
            <Text weight="semibold" color={scores?.status === 'needs_attention' ? 'warning' : undefined}>
              {scores ? statusWord(scores) : 'Latest run'}
            </Text>
            {run.synthetic ? <Text color="warning">Fictional data</Text> : null}
          </Box>
          <Text>{runCounts(run)}</Text>
          {trend === null ? null : <Text>{trend}</Text>}
          {(scores?.attention ?? []).map(item => <Text color="warning">{`Attention, ${describeAttention(item)}`}</Text>)}
          <Text dimColor>{assessed(run.assessmentDate, await $.clock.now())}</Text>
          {run.attempts.total > 0 ? <Text dimColor>{`${run.attempts.retrieved} of ${run.attempts.total} sources retrieved`}</Text> : null}
          <Text dimColor>{`Processing state ${run.state}, `}<Text mono>{run.id}</Text></Text>
          <Text dimColor>{PANEL_NOTICE}</Text>
        </Box>
        <Box flexDirection="column">
          {heading('Next steps')}
          {ranked === null ? <Text dimColor>Ranking the steps</Text> : steps === null ? <Text dimColor>Ranking unavailable; see the report</Text>
            : steps.length === 0 ? <Text dimColor>No recorded step is open</Text> : null}
          {(steps ?? []).map((step, index) => entry(String(index + 1), describeStep(step), unblocks(step)))}
          {steps && steps.length > 0
            ? <Box><Button key="next" label="Start step 1" variant="primary" hotkey="n" onPress={() => runSkill($, 'eucg-next')} /></Box> : null}
        </Box>
        <Box flexDirection="column">
          {heading(`Questions for the owner (${run.questionsTotal})`)}
          {questions.length === 0 ? <Text dimColor>Every declared fact is declared or observed</Text> : null}
          {questions.map(item => {
            const code = codeLine(item.id)
            return (
              <Box flexDirection="row" gap={2}>
                <Box width={11} flexShrink={0}><Text dimColor>{item.basis}</Text></Box>
                <Text>{words(item.id)}{code ? <Text dimColor mono>{`  ${code}`}</Text> : null}</Text>
              </Box>
            )
          })}
          {run.questionsTotal > questions.length ? <Text dimColor>{`${run.questionsTotal - questions.length} more in the report`}</Text> : null}
          {questions.some(item => codeLine(item.id) !== undefined)
            ? <Box><Button key="confirm" label="Confirm against the code" onPress={() => runSkill($, 'eucg-next', 'facts')} /></Box> : null}
        </Box>
        <Box flexDirection="column">
          {heading('Open gaps by area')}
          {run.areas.length === 0 ? <Text dimColor>No open gaps recorded</Text> : null}
          {run.areas.map(item => entry(String(item.count), item.area))}
        </Box>
        {scores ? (
          <Box flexDirection="column">
            {heading('Review progress, points out of 10')}
            {scores.meters.map(meter => meterRow(describeMeter(scores, meter)))}
            {meterRow({ points: '', label: 'Screening', detail: `${scores.screened} of 11 legal families, not scored` })}
            <Text dimColor>{SCORE_NOTICE}</Text>
          </Box>
        ) : null}
        <Box flexDirection="column">
          {heading('Open in the browser')}
          <Box flexDirection="row" flexWrap="wrap" gap={1}>
            <Button key="dashboard" label="Dashboard" hotkey="d" onPress={() => openReport($, run.dir, true)} />
            <Button key="report" label="Report" hotkey="o" onPress={() => openReport($, run.dir)} />
            <Button key="graph" label="Project graph" onPress={() => openGraph($)} />
          </Box>
          {viewForRun ? <Link href={`file://${viewForRun}`} label="Link to the written report" /> : null}
        </Box>
        <Box flexDirection="column">
          {heading('Continue in the chat')}
          <Box flexDirection="row" flexWrap="wrap" gap={1}>
            <Button key="gaps" label="List the gaps" hotkey="g" onPress={() => runSkill($, 'eucg-gaps')} />
            {review}
            {audit(false)}
            <Button key="refresh" label="Refresh" onPress={() => refresh($, true)} />
            {help}
          </Box>
        </Box>
      </Box>
    )
  })

  // A run usually finishes inside a turn (/eucg-audit), so the band rereads after each one.
  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    await refresh($)
    return done
  })

  // Two rows: the state of the latest run, then the one next action. Everything else is in the panel.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const b = { ...EMPTY, ...(await read($, band)) }
    if (e.props.hasSurvey || !b.isActive) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    const folded = await read($, isFolded)
    const run = b.run
    const stored = await read($, nextSteps)
    const ranked = run !== null && stored?.dir === run.dir ? stored : null
    const step = ranked?.steps?.[0]
    const scores = ranked?.scores ?? null
    const action = step === undefined ? null : `Next: ${describeStep(step)}`
    const status = run === null ? b.problem ?? 'No completed run yet' : scores ? `${statusWord(scores)}, ${runCounts(run)}` : runCounts(run)
    const fictional = run?.synthetic ? <Text color="warning">Fictional data</Text> : null
    const fold = <Button key="fold" label={folded ? 'Show' : 'Hide'} plain dimColor onPress={() => update($, isFolded, value => !value)} />
    if (folded) {
      return (
        <Box flexDirection="row" flexWrap="wrap" columnGap={2}>
          <Text dimColor>EU Compliance Guard</Text>
          <Text dimColor>{action === null ? status : scores ? `${statusWord(scores)}. ${action}` : action}</Text>
          {fictional}
          {fold}
        </Box>
      )
    }
    const isRanking = run !== null && ranked === null
    return (
      <Box flexDirection="column">
        <Box flexDirection="row" flexWrap="wrap" columnGap={2}>
          <Text weight="semibold">EU Compliance Guard</Text>
          <Text>{status}</Text>
          {fictional}
          {fold}
        </Box>
        <Box flexDirection="row" flexWrap="wrap" columnGap={2}>
          {action !== null ? <Text>{action}</Text> : isRanking ? <Text dimColor>Ranking the next step</Text> : null}
          {action !== null ? <Button key="next" label="Start" variant="primary" hotkey="n" onPress={() => runSkill($, 'eucg-next')} />
            : isRanking ? null : <Button key="audit" label="Run an audit" variant="primary" hotkey="a" onPress={() => runSkill($, 'eucg-audit')} />}
          <Button key="panel" label="Open panel" hotkey="p" onPress={() => openPanel($)} />
          <Text dimColor>Not a compliance verdict</Text>
        </Box>
      </Box>
    )
  })
}
