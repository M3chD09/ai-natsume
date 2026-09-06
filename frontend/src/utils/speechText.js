const TERMINAL_PUNCTUATION = new Set(['。', '！', '？', '!', '?', '…'])

function isTerminalPunctuation(char) {
    return TERMINAL_PUNCTUATION.has(char)
}

/** Take the next sentence-sized segment from streamed text, or null when no boundary is ready. */
export function takeSpeechSegment(text, force = false) {
    if (!text) return null

    for (let i = 0; i < text.length; i++) {
        const char = text[i]

        if (char === '\n') {
            if (text.slice(0, i).trim()) return text.slice(0, i + 1)
            continue
        }

        if (isTerminalPunctuation(char)) {
            let end = i + 1
            while (end < text.length && isTerminalPunctuation(text[end])) end++
            return text.slice(0, end)
        }

        // English periods are ambiguous, so only treat them as a boundary before whitespace.
        // A trailing period at the chunk end may still be a decimal ("3.14" split across
        // chunks); the tail is force-flushed on finish instead of splitting here.
        if (char === '.' && i + 1 < text.length && (/\s/.test(text[i + 1]) || text[i + 1] === '.')) {
            let end = i + 1
            while (end < text.length && (isTerminalPunctuation(text[end]) || text[end] === '.')) end++
            return text.slice(0, end)
        }
    }

    return force ? text : null
}
