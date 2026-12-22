# Mouth-motion prompt library (performance lip-sync)

Use these with image-to-video / reference-to-video after locking a character face.

## Extreme close-up
Extreme close-up lip-sync singing performance. Subject continuously articulates lyrics with clear exaggerated mouth shapes: lips open and close rhythmically, jaw drops and rises, teeth and tongue visible on vowels, natural micro head bobs on the beat. Eyes locked on camera then half-close on high notes. Strong continuous lip-sync motion for the entire take — never a static face. Photoreal music video, film grain, steady camera.

## Medium stage
Medium close-up music video lip-sync. Subject sings with continuous clear mouth articulation: lips and jaw move nonstop forming lyrics, open-mouth vowels, closed consonants, natural breathing between phrases. Slight shoulder sway and head movement in time. Continuous lip-sync for the full take, never frozen lips. Cinematic film grain, subtle camera push-in.

## Emotional night verse
Subject sings with continuous emotional lip-sync. Mouth opens wide on notes then closes between words, jaw and lips constantly articulating lyrics, expressive hand gestures, eyes closed then open. Strong continuous mouth movement matching a vocal performance. City bokeh, cinematic lighting.

## Talking-head speech
Close talking-head, subject speaking to camera with natural conversational lip motion, clear jaw movement, soft blinks, subtle head nods. Photoreal, soft key light, shallow depth of field. Continuous mouth articulation — never frozen lips.

## Character lock template
Append identity locks after the motion prompt, e.g.:
`Keep face identity fixed: [hair], [features], [accessories]. Do not change proportions.`

## One lyric line, timed for later audio

For a clip you will line up with a song afterward, keep one lyric line, face to camera, and the mouth visible. Trim the audio to about 4 to 8 seconds first.

The browser builder in `web/` writes a Grok Imagine prompt and a Muse prompt from the photo, outfit, stage style, clip window, and that lyric. Mouth stays closed before the first word and opens on the first syllable. Hands stay off the mouth. No subtitles.

Serve it with `python3 -m http.server 4173 --directory web`.
