import { test } from 'node:test'
import assert from 'node:assert/strict'
import { blocksOf, chain, sharesOf } from './babel/reader/flow.js'
import { breakLines, placeLine, regionsOf, setPage, tokensOf } from './babel/reader/fit.js'
import { tied } from './babel/reader/lines.js'
import { movedTo, sentenceAt, wordsIn } from './babel/reader/placed.js'
import { page } from './tools/made_up_page.mjs'

const measure = (text, isWide) => (isWide ? 1 : 0.5 * [...text].length)
const rulerOf = (blocks) => (block) => {
  assert.ok(blocks.includes(block), 'only a paragraph of the page has a typeface')
  return measure
}
const lay = (text, to, wide, how = {}) => {
  const tokens = tokensOf([{ text, k: 0 }], { to, measure })
  return breakLines(tokens, wide, { measure, ...how }).map((line) => placeLine(line, wide, { isSet: !line.isLast }))
}
const said = ({ boxes }) => boxes.map(({ text }) => text).join('')
const near = (a, b, far = 1e-6) => Math.abs(a - b) < far

const ENGLISH = ['The harbour was quiet that evening and the boats lay', 'side by side along the wall, while the water moved a', 'little under them and the lamps were lit one by one.', 'Nobody came.']
const CHINESE = '那天晚上港口很安静，船只靠墙并排停着，水在船下轻轻晃动，灯一盏一盏地亮了。没有人来。'
const setting = (rows, text, to, more = {}) => {
  const [W, H] = [660, 1000]
  const words = page(rows)
  const blocks = chain(blocksOf(words), null, null).map((block) => ({ ...block, style: 'a', font: { id: 'times' } }))
  for (const block of blocks) block.said = { block, shares: sharesOf(block, typeof text === 'string' ? block.sentences.map((_, k) => (k ? 'Personne.' : text)) : block.sentences.length === 1 ? [text] : text) }
  return { W, H, words, blocks, ...setPage(blocks, { W, H, to, size: 1, layout: 'place', words, others: [], hyphens: null, ruler: rulerOf(blocks), ...more }) }
}

test('a small word on a card stays with the word that follows', () => {
  assert.equal(tied('Редактор, сведущий в каббале и в нумерологии', 'ru'), 'Редактор, сведущий в\u00a0каббале и в\u00a0нумерологии')
  assert.equal(tied('The keeper of the house', 'en'), 'The\u00a0keeper of the\u00a0house')
  assert.equal(tied('A casa à beira do mar', 'pt-BR'), 'A\u00a0casa à\u00a0beira do\u00a0mar')
  for (const [text, to] of [['灯塔的看守人', 'zh-Hans'], ['항구의 집', 'ko'], ['as is', undefined]]) assert.equal(tied(text, to), text)
})

test('a line starts with no closing sign and ends with no opening sign', () => {
  const lines = lay('港口很安静，船只（两艘）靠墙停着：“谁来了？”没有人回答，《灯》亮了。'.repeat(3), 'zh-Hans', 9).map(said)
  assert.ok(lines.length > 5)
  for (const line of lines) {
    assert.doesNotMatch(line, /^[，。：？！）》”]/)
    assert.doesNotMatch(line, /[（《“]$/)
  }
})

test('a Korean title in brackets stands close to its words, and a particle stays with it', () => {
  const [line] = lay('이 주제는 『조용한 작업장』과 책을 본다', 'ko', 40)
  const at = Object.fromEntries(line.boxes.map(({ text, x }) => [text, x]))
  assert.ok(near(at['『'], at['주제는'] + 1.5 + 0.25 - 0.5) && near(at['조용한'], at['『'] + 1))
  assert.ok(near(at['』'], at['작업장'] + 1.5) && near(at['과'], at['』'] + 0.5))
  for (const wide of [5, 6, 7, 8]) for (const text of lay('이 주제는 『조용한 작업장』과 책을 본다', 'ko', wide).map(said)) assert.doesNotMatch(text, /^[』과]|『$/)
})

test('every full line reaches the edge of the column, in Chinese and in French', () => {
  for (const [text, to, wide] of [[CHINESE.repeat(3), 'zh-Hans', 14], ['Le port était calme ce soir et les bateaux dormaient le long du mur pendant que la mer bougeait un peu. '.repeat(3), 'fr', 24]]) {
    const lines = lay(text, to, wide)
    for (const { x0, x1 } of lines.slice(0, -1)) assert.ok(near(x0, 0, 0.6) && near(x1, wide, 0.6), `${to} ${x0} ${x1}`)
  }
})

test('a Chinese dash is one line, and the dot in a name takes little room', () => {
  const [line] = lay('他说——戴维·华莱士来了', 'zh-Hans', 30)
  const [dash, dot] = ['——', '·'].map((sign) => line.boxes.find(({ text }) => text === sign))
  assert.deepEqual([dash.w, dash.isWide, dot.w], [2, true, 0.5])
  for (const line of lay('他说——戴维来了——又走了——'.repeat(3), 'zh-Hans', 6).map(said)) assert.doesNotMatch(line, /^—/)
})

test('nothing is lost and nothing is added', () => {
  const plain = (text) => text.replace(/\s/g, '')
  assert.equal(plain(lay(CHINESE, 'zh-Hans', 7).map(said).join('')), plain(CHINESE))
  const french = 'Il dit : « Le port est calme ! » et partit vers la mer aujourd’hui.'
  assert.equal(plain(lay(french, 'fr', 12).map(said).join('')), plain(french))
})

test('Thai breaks between its words, and a line without spaces stays close', () => {
  const lines = lay('เรือจอดเรียงรายอยู่ข้างกำแพงท่าเรือที่เงียบสงบในคืนนั้นน้ำขึ้นช้าๆและไม่มีใครมา'.repeat(3), 'th', 11)
  assert.ok(lines.length > 5)
  for (const line of lines) {
    assert.doesNotMatch(said(line), /^[ๆฯ]/)
    line.boxes.slice(1).forEach(({ x }, k) => assert.ok(x - line.boxes[k].x - line.boxes[k].w < 0.15, said(line)))
  }
})

test('a French sign stays with its word', () => {
  for (const wide of [6, 8, 10, 12, 14]) for (const line of lay('Vraiment ? Oui ! Il dit : « Le port est calme » ; puis rien.', 'fr', wide).map(said)) assert.doesNotMatch(line, /^[?!:;»]|«$/)
})

test('the number of a note never starts a line', () => {
  for (let wide = 5; wide < 16; wide += 1) for (const line of lay('港口很安静。¹² 船只靠墙停着。²⁴ 没有人来，灯亮了。⁶ 完。', 'zh-Hans', wide).map(said)) assert.doesNotMatch(line, /^[⁰¹²³⁴-⁹]/)
})

test('the translation stands in the lines of the original', () => {
  const { lines, blocks, W, H } = setting(ENGLISH, [CHINESE.slice(0, -5), CHINESE.slice(-5)], 'zh-Hans')
  const [{ x0, x1, y0, y1 }] = blocks
  assert.ok(lines.length > 1)
  for (const line of lines) assert.ok(line.x0 >= x0 * W - 1 && line.x1 <= x1 * W + 1 && line.y > y0 * H && line.y < y1 * H + 1)
  assert.ok(near(lines[0].y, blocks[0].lines[0].base * H, 0.5))
})

test('a long translation gets smaller letters, and all paragraphs the same', () => {
  const rows = [...ENGLISH, ...ENGLISH.map((text, k) => ({ text, base: 0.3 + 0.022 * k }))]
  const short = setting(rows, [CHINESE.slice(0, 20), '没有人来。'], 'zh-Hans')
  const [one, two] = [short.lines.find(({ block }) => block === short.blocks[0]).size, short.lines.find(({ block }) => block === short.blocks[1]).size]
  assert.ok(near(one, two, 0.7), `${one} ${two}`)
  const long = setting(ENGLISH, [CHINESE.repeat(4), '没有人来。'], 'zh-Hans')
  assert.ok(long.lines[0].size < one)
})

test('Arabic runs from the right', () => {
  const { lines, W, blocks } = setting(ENGLISH, ['كان الميناء هادئا في ذلك المساء وكانت القوارب راسية بجانب الجدار', 'لم يأت أحد.'], 'ar')
  assert.ok(near(lines[0].x1, blocks[0].x1 * W, 1.5))
  assert.ok(lines[0].boxes[0].x > lines[0].boxes.at(-1).x)
})

test('a place on the translation leads to its sentence, and back', () => {
  const sheet = setting(ENGLISH, [CHINESE.slice(0, -5), CHINESE.slice(-5)], 'zh-Hans')
  const last = sheet.lines.at(-1)
  const found = sentenceAt(sheet, (last.x1 - 2) / sheet.W, last.y / sheet.H)
  assert.equal(found.text, 'Nobody came.')
  const line = sheet.words.lines[3]
  const boxes = movedTo({ read: { words: sheet.words }, placed: sheet }, { x0: line.x0, x1: line.x1, y0: line.y0, y1: line.y1 })
  assert.equal(boxes.length, 1)
  assert.ok(near(boxes[0].base * sheet.H, last.y, 0.5))
  assert.equal(sentenceAt(sheet, 0.5, 0.95), null)
})

test('paragraphs of another kind or size are set apart', () => {
  const block = (more) => ({ kind: 'body', style: 'a', h: 0.016, x0: 0.1, x1: 0.9, y0: 0.1, lines: [{ base: 0.12 }, { base: 0.142 }], ...more })
  const below = { y0: 0.15, lines: [{ base: 0.164 }, { base: 0.186 }] }
  assert.equal(regionsOf([block(), block(below)]).length, 1)
  for (const other of [{ h: 0.02 }, { kind: 'note' }, { style: 'b' }, { inset: 0.05 }]) assert.equal(regionsOf([block(), block({ ...below, ...other })]).length, 2)
})

test('words are found by their ink when the scan gives wrong places', () => {
  const [wide, high] = [200, 10]
  const ink = new Uint8Array(wide * high)
  const real = [[4, 60], [72, 90], [102, 190]]
  for (const [from, to] of real) for (let x = from; x < to; x += 1) if (x % 6) ink[5 * wide + x] = 255
  const found = wordsIn({ wide, high, ink, px: 20 }, [[0, 50], [55, 80], [85, 199]], 20, ['harbou', 'at', 'evenings'])
  found.forEach(([from, to], k) => assert.ok(Math.abs(from - real[k][0]) < 3 && Math.abs(to - real[k][1]) < 3, JSON.stringify(found)))
})

const FRENCH = 'Le port était calme ce soir et les bateaux dormaient le long du mur. Le vieux gardien avait allumé la lampe, et personne ne vint. '
const joined = ({ tokens }) => tokens.map((token) => (token.glue ? (token.isJoint ? '' : ' ') : token.text)).join('')
const rows = (text, to, wide, how) => breakLines(tokensOf([{ text, k: 0 }], { to, measure, hyphens: how?.hyphens }), wide, { measure, ...how })

test('a title stays with its name, a number with its measure, and a paragraph ends with more than one word', () => {
  for (let wide = 15; wide < 34; wide += 1) {
    const lines = rows('Hier soir M. Bennet et Mme Long ont vu M. Morris à la maison de M. Bingley, qui est à 30 km de Meryton et de Longbourn.', 'fr', wide).map(joined)
    for (const line of lines.slice(0, -1)) assert.doesNotMatch(line, /(?:^|\s)(?:M\.|Mme|30)$/, `${wide}: ${line}`)
    assert.ok(lines.at(-1).trim().length > 3, `${wide}: ${lines.at(-1)}`)
  }
})

const LIGHTHOUSE = {
  hu: ['a az egy és hogy nem', 'Az őr minden este felment a keskeny lépcsőn, és meggyújtotta a lámpát, aztán sokáig állt az ablaknál, és nézte a tengert. Ismerte az összes hajót, és tudta, hogy egy közülük nem tért vissza.'],
  ro: ['pe la și de care nu', 'Paznicul urca în fiecare seară pe scara îngustă și aprindea lampa, apoi stătea mult timp la fereastră și privea marea. Vorbea cu sora lui despre prețul de la piață și despre drumul de la oraș.'],
  fi: ['ja tai mutta että', 'Vartija nousi joka ilta portaita ylös ja sytytti lampun, ja sitten hän seisoi kauan ikkunan ääressä ja katsoi merelle. Hän tiesi, että yksi laiva ei palannut, mutta ei puhunut siitä.'],
  el: ['το τη την ο η στο και για των', 'Ο φύλακας ανέβαινε κάθε βράδυ τη στενή σκάλα και άναβε τη λάμπα, και μετά στεκόταν πολλή ώρα στο παράθυρο και κοίταζε τη θάλασσα. Μιλούσαν για τον καιρό και για την τιμή των ψαριών.'],
  tr: ['ve bir ama', 'Bekçi her akşam dar merdivenden çıkar ve lambayı yakar, sonra uzun süre bir pencerenin önünde durup denize bakardı. Çay içer ve havadan ya da yeni bir yoldan konuşurlardı, ama kimse sormazdı.'],
  vi: ['và của ở về những', 'Người gác hải đăng mỗi tối đều leo lên cầu thang hẹp và thắp đèn, rồi đứng rất lâu bên cửa sổ và nhìn ra biển. Khi em gái của ông đến, họ nói những chuyện ở chợ và trong thành phố.'],
  id: ['di dan ke yang dari', 'Penjaga itu setiap malam naik tangga yang sempit dan menyalakan lampu, lalu berdiri lama di dekat jendela dan memandang ke laut. Ia ingat kapal yang tidak kembali dari perjalanan yang jauh.'],
  he: ['של על אל את', 'השומר עלה בכל ערב במדרגות הצרות והדליק את המנורה, ואחר כך עמד זמן רב ליד החלון והביט אל הים. הם דיברו על מחיר הדגים ועל הדרך החדשה של העיר ושתו את התה.'],
  ar: ['في من إلى على عن', 'كان الحارس يصعد كل مساء على الدرج الضيق ويشعل المصباح، ثم يقف طويلا قرب النافذة وينظر إلى البحر. ويتحدثان عن الطقس وعن ثمن السمك في المدينة، وعن سفينة لم تعد من البحر.'],
  fa: ['از به و که', 'نگهبان هر شب از پله های باریک بالا می رفت و چراغ را روشن می کرد و بعد کنار پنجره می ایستاد و به دریا نگاه می کرد. با هم از هوا و قیمت ماهی و راه تازه ای که در شهر بود حرف می زدند.'],
}

test('a small word stays with the word that follows in the other languages too', () => {
  const whole = { ends: 0, alone: 0 }
  for (const [to, [small, text]] of Object.entries(LIGHTHOUSE)) {
    const all = [16, 18, 20, 22, 24, 26, 28, 30].flatMap((wide) => rows(text, to, wide, { isRag: true }).slice(0, -1).map((line) => joined(line).trim().split(/\s+/).at(-1).toLowerCase()))
    const alone = all.filter((word) => small.split(' ').includes(word))
    assert.ok(alone.length <= 0.15 * all.length, `${to}: ${alone.length} of ${all.length}: ${alone}`)
    whole.ends += all.length
    whole.alone += alone.length
  }
  assert.ok(whole.alone <= 0.05 * whole.ends, `${whole.alone} of ${whole.ends}`)
})

test('a Hindi line starts with no word that belongs to the one before', () => {
  const text = 'गाँव के लोग कहते थे कि नदी के उस पार एक पुराना घर है जिसमें कोई नहीं रहता। लड़के ने अपनी बहन से कहा कि वह सुबह होते ही वहाँ जाएगा और दोपहर तक लौट आएगा। माँ को यह बात अच्छी नहीं लगी।'
  for (let wide = 14; wide < 31; wide += 1) for (const line of rows(text, 'hi', wide, { isRag: true }).slice(1)) assert.doesNotMatch(joined(line).trim(), /^(?:के|से|ने|को|तक|ही)(?:\s|$)/, `${wide}`)
})

test('a word that belongs to the one before does not start a line', () => {
  const texts = {
    ko: ['것이 것은 수 수가 때 때문에 뿐이었고', '그는 돌아오지 못한 배가 어느 것인지 알 수 있었다. 누이가 찾아올 때 두 사람은 차를 마시며 이야기할 뿐이었고, 그가 왜 혼자 남은 것이 아닌지 묻는 사람은 없었기 때문에 그는 말할 수가 없었다.'],
    fa: ['را', 'او هر شب چراغ را روشن می کرد و کشتی هایی را که از آنجا می گذشتند می شناخت و نام همه آنها را به یاد داشت و دریا را دوست داشت.'],
    tr: ['da de mi', 'Kız kardeşi de geldi, annesi de geldi, ama o gelmedi mi diye kimse sormadı; deniz de sustu, lamba da söndü, kuşlar da uçup gitti.'],
  }
  for (const [to, [small, text]] of Object.entries(texts)) for (let wide = 14; wide < 31; wide += 1) {
    const starts = rows(text, to, wide, { isRag: true }).slice(1).map((line) => joined(line).trim().split(/\s+/)[0])
    assert.ok(starts.filter((word) => small.split(' ').includes(word)).length <= 1, `${to} ${wide}: ${starts}`)
  }
})

const ends = (text, to, how, bad, from = 16) => Array.from({ length: 16 }, (_, k) => k + from).flatMap((wide) => rows(text, to, wide, how).map(joined).map((line) => line.trim()).filter((line, k, all) => bad(line, all[k + 1])))

test('a dash stays with the word before it, and a new speech may start a line', () => {
  const texts = {
    en: 'The keeper went up the stairs – slowly – and then he lit the lamp – as always – and he looked at the sea – for hours – while the boats came home.',
    ru: 'Смотритель маяка — старый человек — каждый вечер зажигал лампу — и долго смотрел на море — туда, где стояли лодки — пока не темнело.',
  }
  for (const [to, text] of Object.entries(texts)) assert.deepEqual(ends(text, to, { isRag: true }, (_, next) => /^[–—]/.test(next ?? '')), [], to)
  const bindOf = (text) => tokensOf([{ text, k: 0 }], { to: 'fr', measure }).filter(({ glue }) => glue).map(({ bind }) => bind)
  assert.ok(bindOf('la mer – toujours')[1] > 10)
  assert.equal(bindOf('Il parle. – Non.')[1], 0)
})

test('an item keeps its number, and most names stay whole', () => {
  const list = 'You need three things for this work: 1. a lamp with oil, 2. a long rope, 3. a good friend, and (a) time or (b) patience, or both of them in the end.'
  assert.deepEqual(ends(list, 'en', { isRag: true }, (line, next) => next && /(?:^|\s)(?:\d\.|\([ab]\))$/.test(line)), [])
  const names = 'In the evening Anna Karenina met Peter Walsh and Clara Bow near the house of Thomas Mann, and later Emma Stone came with John Keats to see them.'
  assert.ok(ends(names, 'en', { isRag: true }, (line, next) => next && /(?:Anna|Peter|Clara|Thomas|Emma|John)$/.test(line)).length <= 6)
})

test('a number stays with a long word that it counts, and a year does not', () => {
  const texts = {
    de: ['Für die Arbeit brauchte er drei Dinge: eine Dose Öl, die für 12 Tage reichte, ein Seil von 30 Metern und einen guten Freund in der Stadt, der ihm half.', /(?:12|30)$/],
    el: ['Για τη δουλειά χρειαζόταν τρία πράγματα: λάδι που διαρκούσε 12 ημέρες, ένα σχοινί 30 μέτρων και έναν καλό φίλο στην πόλη που τον βοηθούσε.', /(?:12|30)$/],
  }
  for (const [to, [text, number]] of Object.entries(texts)) assert.deepEqual(ends(text, to, { isRag: true }, (line, next) => next && number.test(line)), [], to)
  const binds = tokensOf([{ text: 'In 1850 the 30 metres', k: 0 }], { to: 'en', measure }).filter(({ glue }) => glue).map(({ bind }) => bind)
  assert.equal(binds[1], 0)
  assert.ok(binds[3] > 3)
})

test('the short first word of a sentence does not stand alone at the end of a line', () => {
  const text = 'Als seine Schwester Clara Bow ihn besuchte, tranken sie Tee am kleinen Tisch beim Ofen. Sie sprachen über das Wetter und über den Fischpreis. Er war allein.'
  assert.ok(ends(text, 'de', { isRag: true }, (line, next) => next && /\. (?:Sie|Er)$/.test(line)).length <= 1)
  const spaces = tokensOf([{ text: 'Der Ofen. Sie sah die Tür.', k: 0 }], { to: 'de', measure }).filter(({ glue }) => glue)
  assert.ok(spaces[2].bind > spaces[4].bind && spaces[4].bind > 0)
})

test('a number stays with what it counts in Chinese and Japanese', () => {
  const texts = {
    'zh-Hans': '他走了12公里才到港口，在那里等了3天，又花了45分钟爬上灯塔，灯塔高30米，里面有200级台阶，他每年来2次。',
    ja: '彼は12キロ歩いて港に着き、そこで3日待って、45分かけて灯台に登った。灯台の高さは30メートルで、階段は200段あり、年に2回来る。',
  }
  for (const [to, text] of Object.entries(texts)) for (const isRag of [true, false]) assert.deepEqual(ends(text, to, { isRag }, (line, next) => next && /\d$/.test(line), 12), [], `${to} ${isRag}`)
})

test('Portuguese of Brazil keeps its small words like Portuguese', () => {
  const text = 'O guarda do farol subia todas as noites a escada estreita e acendia a lâmpada, e depois ficava muito tempo à janela a olhar para o mar.'
  for (const wide of [16, 20, 25, 30]) assert.deepEqual(rows(text, 'pt-BR', wide, { isRag: true }).map(joined), rows(text, 'pt', wide, { isRag: true }).map(joined))
})

test('ragged lines have no steps, no hole and no block', () => {
  for (const wide of [16, 20, 25, 30]) {
    const lines = rows(FRENCH.repeat(4), 'fr', wide, { isRag: true }).slice(0, -1)
    const shares = lines.map(({ natural }) => natural / wide)
    assert.ok(Math.min(...shares) > 0.72, `${wide}: ${Math.min(...shares)}`)
    assert.ok(Math.max(...shares) <= 1.001)
    const steps = shares.slice(1).map((share, k) => share - shares[k])
    const stairs = steps.slice(2).filter((step, k) => [steps[k], steps[k + 1], step].every((one) => one > 0.02) || [steps[k], steps[k + 1], step].every((one) => one < -0.02))
    assert.ok(stairs.length <= 1, `${wide}: ${shares.map((share) => share.toFixed(2))}`)
    for (const line of lines) assert.equal(line.ratio, 0)
  }
})

test('a line with one word is never stretched when a cut word can fill it', () => {
  const hyphens = { points: (word) => (word === 'Veränderungen' ? [3, 5, 7, 10] : []) }
  const [first] = rows('Drei Veränderungen machten die neuen Systeme möglich und das Maßband kam.', 'de', 9.4, { indent: 1.8, hyphens }).map(joined)
  assert.notEqual(first, 'Drei')
})

test('a heading breaks into lines of the same length', () => {
  const lines = rows('Von der langen Reise nach dem Hafen am Ende der Welt', 'de', 17, { isBalanced: true })
  assert.equal(lines.length, 2)
  assert.ok(Math.abs(lines[0].natural - lines[1].natural) < 5)
})

test('a line of a poem that is too long goes on with an indent', () => {
  const [first, second, last] = rows('Und jede Schönheit weicht einst von der Schönheit fort', 'de', 17, { isRag: true, hang: 1.6 }).concat(null)
  assert.deepEqual([first.indent, second.indent, last], [0, 1.6, null])
})

const paper = (count, right, from = 0) => Array.from({ length: count }, (_, k) => ({ text: ENGLISH[k % 2], x1: right(k), base: 0.12 + 0.022 * (k + from) }))

test('ragged print stays ragged and full print stays full, also when a scan is not exact', () => {
  const ragged = setting([...paper(8, (k) => [0.9, 0.82, 0.87, 0.79, 0.85, 0.81, 0.88, 0.8][k]), ENGLISH[3]], FRENCH.repeat(3), 'fr')
  const full = setting([...paper(8, (k) => 0.88 + [0, 0.004, 0.002, 0.02, 0.003, 0, 0.004, 0.002][k]), ENGLISH[3]], FRENCH.repeat(3), 'fr')
  const edges = ({ lines }) => lines.slice(0, 5).map(({ x1 }) => x1)
  assert.ok(Math.max(...edges(ragged)) - Math.min(...edges(ragged)) > 8)
  assert.ok(Math.max(...edges(full)) - Math.min(...edges(full)) < 8)
})

test('running text around a quotation and a heading has one size and one space between lines', () => {
  const quote = ENGLISH.slice(0, 3).map((text, k) => ({ text, x0: 0.16, x1: 0.84, h: 0.0148, base: 0.22 + 0.022 * k }))
  const after = ENGLISH.slice(0, 3).map((text, k) => ({ text, base: 0.36 + 0.022 * k }))
  const { lines, blocks } = setting([...ENGLISH.slice(0, 3), ...quote, { text: 'The Lamps', x1: 0.3, h: 0.02, base: 0.32 }, ...after], FRENCH, 'fr')
  assert.deepEqual(blocks.map(({ kind }) => kind), ['body', 'body', 'head', 'body'].map((kind, k) => (k === 1 ? blocks[1].kind : kind)))
  const own = (k) => lines.filter(({ block }) => block === blocks[k])
  const pitch = (all) => (all.at(-1).y - all[0].y) / (all.length - 1)
  assert.ok(near(own(0)[0].size, own(3)[0].size, 1e-6))
  assert.ok(near(pitch(own(0)), pitch(own(3)), 0.01))
  assert.ok(own(1)[0].size < own(0)[0].size)
  lines.slice(1).forEach(({ y }, k) => assert.ok(y > lines[k].y))
})

test('a page keeps the size that the book has', () => {
  const free = setting([...paper(12, () => 0.9)], CHINESE.repeat(3), 'zh-Hans')
  const kept = setting([...paper(12, () => 0.9)], CHINESE.repeat(3), 'zh-Hans', { usual: 0.94 })
  assert.ok(free.tone.scale > 1 && kept.tone.scale <= 0.97)
  assert.ok(kept.lines[0].size < free.lines[0].size)
  const wider = setting([...paper(12, () => 0.9)], CHINESE.repeat(3), 'zh-Hans', { usual: 0.94, em: free.tone.em * 1.03 })
  assert.ok(near(wider.lines[0].size / kept.lines[0].size, 1.03, 1e-3))
})

test('the lines of a table of contents have one size and end before their numbers', () => {
  const entries = ['The Harbour .................. 4', 'A Bibliography ............... 41', 'Lamps ........................ 9'].map((text, k) => ({ text, base: 0.2 + 0.03 * k }))
  const words = page(entries)
  const blocks = chain(blocksOf(words), null, null).map((block) => ({ ...block, style: 'a', font: { id: 'times' } }))
  const said = ['Der Hafen und sein langes Ufer', 'Literaturverzeichnis', 'Lampen']
  blocks.forEach((block, k) => { block.said = { block, shares: sharesOf(block, [said[k]]) } })
  const { lines } = setPage(blocks, { W: 660, H: 1000, to: 'de', size: 1, layout: 'place', words, others: [], hyphens: null, ruler: rulerOf(blocks) })
  assert.equal(new Set(lines.map(({ size }) => size.toFixed(4))).size, 1)
  lines.forEach((line, k) => {
    const [{ until }] = blocks[k].lines
    assert.ok(line.x1 < until * 660 && line.leader.from > line.x1 && line.leader.until < until * 660)
  })
})

const placedOf = ({ lines }) => lines.map(({ x0, x1, y, size, block }) => ({ x0, x1, y0: y - 0.74 * size, y1: y + 0.1 * size, size, block }))
const collisions = (made) => {
  const rows = placedOf(made)
  return rows.flatMap((one, k) => rows.slice(k + 1).filter((other) => { const least = Math.min(one.size, other.size); return Math.min(one.x1, other.x1) - Math.max(one.x0, other.x0) > 0.7 * least && Math.min(one.y1, other.y1) - Math.max(one.y0, other.y0) > 0.4 * least }))
}
const twice = (block) => block.sentences.map(([from, to]) => `${block.whole.slice(from, to)} ${block.whole.slice(from, to)}`)
const laid = (blocks, how = {}) => {
  const [W, H] = [660, 1000]
  const own = blocks.map((block) => ({ ...block, style: 'a', font: { id: 'times' } }))
  for (const block of own) block.said = { block, shares: sharesOf(block, (how.say ?? twice)(block)) }
  return { ...setPage(own, { W, H, to: 'fr', size: 1, layout: 'place', words: null, others: [], hyphens: null, ruler: rulerOf(own) }), blocks: own }
}
const chained = (rows) => chain(blocksOf(page(rows)), null, null)

test('a page never has words on other words, whatever its paragraphs are taken for', () => {
  const rows = [...ENGLISH.slice(0, 3), ...ENGLISH.slice(0, 3).map((text, k) => ({ text, base: 0.25 + 0.022 * k })), ...ENGLISH.slice(0, 3).map((text, k) => ({ text, base: 0.4 + 0.022 * k }))]
  const plain = chained(rows)
  assert.deepEqual(plain.map(({ kind }) => kind), ['body', 'body', 'body'])
  const faults = [
    { h: 0.11, kind: 'head' }, { h: 0.11 }, { column: { left: 0.1, right: 0.2 } }, { align: 'right', column: { left: -0.4, right: 0.9 } }, { lines: plain[0].lines, h: 0.05 }, { kind: 'caption', h: 0.07 },
  ]
  for (const fault of faults) for (const at of [0, 1, 2]) {
    const made = laid(plain.map((block, k) => (k === at ? { ...block, ...fault } : block)))
    assert.equal(collisions(made).length, 0, JSON.stringify([Object.keys(fault), at]))
    assert.ok(made.blocks.length - made.left.length >= 2, `${JSON.stringify(Object.keys(fault))} at ${at} leaves ${made.left.length}`)
    assert.ok(made.left.every((block) => !made.lines.some((line) => line.block === block)))
  }
})

test('a text that a file has twice stands once', () => {
  const [block] = chained(ENGLISH.slice(0, 3))
  const made = laid([block, { ...block, lines: block.lines.map((line) => ({ ...line, base: line.base + 0.004 })) }])
  assert.equal(collisions(made).length, 0)
  assert.equal(made.left.length, 1)
})

test('two paragraphs that share a row of the page both keep their words', () => {
  const [first] = chained(ENGLISH.slice(0, 3))
  const rest = ['from the old harbour master, and he kept', 'a lamp in each window of his small house']
  const row = first.lines.at(-1).base
  for (const down of [0.001, 0.004]) for (const some of [rest.slice(0, 1), rest]) for (const h of [0.012, 0.016]) {
    const [second] = chained(some.map((text, k) => ({ text, h, base: row + down + 0.022 * k })))
    const made = laid([first, { ...second, kind: 'caption' }])
    assert.equal(collisions(made).length, 0)
    assert.ok([0, 2].includes(made.left.length), `${JSON.stringify([down, some.length, h])} leaves ${made.left.length}`)
  }
})

test('a paragraph that shares its rows with a very large title keeps its size, and the title its word', () => {
  const rows = [...Array.from({ length: 11 }, (_, k) => ENGLISH[k % 3]), 'and a ship came home with the morning tide.']
  const [block] = chained(rows.map((text, k) => ({ text, base: 0.2 + 0.022 * k })))
  const large = { x0: 0.1, x1: 0.6, h: 0.09 }
  for (const own of [[{ text: 'Morning', base: 0.33 }], [{ text: 'Morning', base: 0.19 }, { text: 'Fishing', base: 0.33 }]]) {
    const [title] = chained(own.map((line) => ({ ...large, ...line })))
    const made = laid([{ ...title, kind: 'head' }, block], { say: ({ text }) => [text] })
    assert.deepEqual([block.lines.length, title.lines.length, collisions(made).length, made.left.length], [12, own.length, 0, 0])
    assert.ok(made.lines.every(({ size }) => size < 1300 * block.h), JSON.stringify(made.lines.map(({ size }) => Math.round(size))))
  }
})

test('a small title that stands in the way does not take a long paragraph with it', () => {
  const [block] = chained(ENGLISH.slice(0, 3))
  const title = chained([{ text: 'Harbour', x0: 0.4, x1: 0.6, base: block.lines[0].base - 0.004 }])[0]
  const made = laid([title, block])
  assert.ok(made.lines.some((line) => line.block.text === block.text))
})

const inChinese = (blocks, texts) => {
  const own = blocks.map((block) => ({ ...block, style: 'a', font: { id: 'times' } }))
  own.forEach((block, k) => { block.said = { block, shares: sharesOf(block, [texts[k]]) } })
  return { ...setPage(own, { W: 660, H: 1000, to: 'zh-Hans', size: 1, layout: 'place', words: null, others: [], hyphens: null, ruler: rulerOf(own) }), blocks: own }
}

test('a few words that stand in the room of a long paragraph are not left under its translation', () => {
  const [few] = chained([{ text: 'of the old harbour lamps', x0: 0.1, x1: 0.45, base: 0.2 }])
  const [long] = chained(['which the keeper lit at dusk', ...ENGLISH.slice(0, 3), ...ENGLISH.slice(0, 2)].map((text, k) => ({ text, x0: k ? 0.1 : 0.5, base: 0.2 + 0.022 * k })))
  const made = inChinese([few, long], ['港口旧灯的看守人。', CHINESE.repeat(3)])
  assert.deepEqual([made.blocks[1].lines.length, collisions(made).length, made.left.length], [6, 0, 0])
  assert.ok(made.blocks.every((block) => made.lines.some((line) => line.block === block)))
})

test('a paragraph with a shorter text on its first rows uses the room down to its own last row', () => {
  const rows = ['from the old harbour master, who had kept the keys', 'and a small lamp in each window of his stone house']
  const [long] = chained([...ENGLISH.slice(0, 3), ...ENGLISH.slice(0, 2)].map((text, k) => ({ text, base: 0.2 + 0.022 * k })))
  const [short] = chained(rows.map((text, k) => ({ text, base: 0.2 + 0.022 * k })))
  const made = inChinese([long, short], [CHINESE.repeat(4), CHINESE])
  assert.deepEqual([made.blocks[0].lines.length, collisions(made).length, made.left.length], [5, 0, 0])
  assert.ok(made.lines.every(({ size }) => size > 11), JSON.stringify(made.lines.map(({ size }) => Math.round(size))))
  assert.ok(Math.max(...made.lines.map(({ y }) => y)) > 1000 * (long.lines.at(-1).base - 0.022))
})

test('labels beside a list whose first rows are wide are all set with the list', () => {
  const at = (row) => 0.2 + 0.022 * row
  const [list] = chained(['Keeper of the lamps Anna Holm', 'Keeper of the boats Peter Lund', 'Maria Strand', 'Jonas Vik', 'Clara Berg', 'Henrik Dahl', 'Sofia Lind', 'Oskar Nord'].map((text, k) => ({ text, x0: k < 2 ? 0.12 : 0.34, x1: 0.56, base: at(k) })))
  const [one] = chained([{ text: 'Harbour master', x0: 0.16, x1: 0.32, base: at(3) }])
  const [two] = chained([{ text: 'Night sailors', x0: 0.1, x1: 0.32, base: at(4) }, { text: 'Ship cook', x0: 0.16, x1: 0.32, base: at(6) }])
  const made = inChinese([{ ...list, kind: 'verse' }, one, two], [CHINESE.repeat(2), '港口主管。', '夜班水手和厨师。'])
  assert.deepEqual([made.blocks[0].lines.length, collisions(made).length, made.left.length], [8, 0, 0])
  assert.ok(made.blocks.every((block) => made.lines.some((line) => line.block === block)))
})

test('a paragraph with a wide column ends before the text that stands beside its rows', () => {
  const short = 'Le port était calme ce soir et les bateaux dormaient'
  const endsAt = (from) => {
    const left = chained(ENGLISH.slice(0, 2).map((text, k) => ({ text, x0: 0.1, x1: 0.45, base: 0.2 + 0.04 * k }))).map((block) => ({ ...block, column: { left: 0.1, right: 0.9 } }))
    const right = chained(ENGLISH.slice(0, 2).map((text, k) => ({ text, x0: 0.55, x1: 0.9, base: from + 0.04 * k })))
    const made = laid([...left, ...right], { say: (block) => block.sentences.map(() => short) })
    return Math.max(...made.lines.filter(({ block }) => left.some(({ text }) => text === block.text) && block.x0 < 0.5).map(({ x1 }) => x1))
  }
  assert.ok(endsAt(0.22) < 0.55 * 660, String(endsAt(0.22)))
  assert.ok(endsAt(0.5) > 0.55 * 660, String(endsAt(0.5)))
})

test('a page with room for each paragraph is set as before', () => {
  const made = laid(chained([...ENGLISH.slice(0, 3), ...ENGLISH.slice(0, 3).map((text, k) => ({ text, base: 0.3 + 0.022 * k }))]), { say: (block) => block.sentences.map(([from, to]) => block.whole.slice(from, to)) })
  assert.deepEqual([made.left.length, collisions(made).length, new Set(made.lines.map(({ size }) => size)).size], [0, 0, 1])
})
