// Replay every recorded game in the core and compare winner and turns with the ladder's record:
//   node tools/verify_replays.cjs /opt/agent-ladder/engine /var/lib/agent-ladder/ladder [FIRST_MATCH]
const fs = require('fs'), path = require('path'), {DatabaseSync} = require('node:sqlite');
const [engine, data, from = '1'] = process.argv.slice(2);
const core = path.dirname(fs.realpathSync(engine + '/node_modules/koishipro-core.js'));
const load = name => require(require.resolve(name, {paths: [engine, core]}));
const {createOcgcoreWrapper, DirScriptReaderEx, SqljsCardReader, playYrpStep} = load('koishipro-core.js');

(async () => {
  const base = engine + '/resources/current/ygopro/base', SQL = await load('sql.js')();
  const wrapper = await createOcgcoreWrapper();
  wrapper.setScriptReader(await DirScriptReaderEx(base));
  wrapper.setCardReader(SqljsCardReader(new SQL.Database(fs.readFileSync(base + '/cards.cdb'))));
  const games = new DatabaseSync(data + '/ladder.sqlite3', {readOnly: true}).prepare(
    'SELECT match, number, first, winner, turns, replay_sha256 AS replay FROM games WHERE match >= ? ORDER BY match, number').all(+from);
  let gone = new Set();  // folders of replays that only the backup has now (ladder_server/archive.py)
  try { gone = new Set(new DatabaseSync(data + '/ladder.sqlite3', {readOnly: true}).prepare('SELECT folder FROM archived').all().map(row => row.folder)); } catch {}
  let same = 0, missing = 0, different = 0, archived = 0;
  for (const game of games) {
    if (!game.replay) { missing++; continue; }
    if (gone.has(Math.floor(game.match / 1000))) { archived++; continue; }
    const file = path.join(data, 'replays', String(Math.floor(game.match / 1000)).padStart(4, '0'), game.match + '-' + game.number + '.yrp');
    let turns = 0, winner = null, failure = '';
    try {
      for (const {result} of playYrpStep(wrapper, new Uint8Array(fs.readFileSync(file)))) {
        const name = result.message?.constructor.name;
        if (name === 'YGOProMsgNewTurn') turns++;
        if (name === 'YGOProMsgWin') winner = result.message.player;
      }
    } catch (error) { failure = String(error).slice(0, 100); }
    const seat = [game.first, game.first === 'a' ? 'b' : 'a'][winner] ?? null;  // a surrender or a timeout leaves no winner in the replay
    if (seat === game.winner && turns === game.turns) same++;
    else { different++; console.log(path.basename(file), 'recorded', game.winner, game.turns, 'replayed', seat, turns, failure); }
  }
  console.log(JSON.stringify({games: games.length, same, different, without_replay: missing, archived}));
})();
