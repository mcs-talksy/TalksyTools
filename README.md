# Creating a New Course

*These instructions are provided in English and are intended for advanced users only.*

*The procedures outlined in this document are not supported in any way. I assume anyone following these procedures has the ability to correct and update the included scripts, prompts and procedures as necessary.*

*For reference, a full JSON course is included in the courses directory.*

## Assumptions:

- Ability to transfer files from your phone to a Mac or PC and back again.
- The ability to understand and edit JSON files.
- Familiarity with Python, pip, etc.
- Use of terminal or similar.
- Use of AI.

## Introduction

Courses and lessons exist in two forms.

1) A simple text format.
2) A set of JSON files.

The application uses the JSON format whilst running. \
In this document we will create courses in text format and later convert it to JSON. \
We will then generate and add a vocabulary to each lesson.

## Talksy Text Format

The Talksy text format is very simple.

It consists of a single text file per language.

- It starts with a description of the course followed by a set of lessons.
- Each lesson consists of a title, a description, an optional list of options followed by a set of exercises.
- Each exercise consists of a context, followed by the exercise text, followed by an alternative form of exercise text, followed by an array of options.

The exercise context, alternative text and options are optional and need not be present.

```
course title: <<course title>>
course description: <<course description>>
course level: "<<level>>"
course targetAgeGroups: <<...>>
course sortOrder: <<...>>
course options: <<...>>

# <<lesson title>>
## <<lesson description>>
## <<lesson options>>          (optional second '##' line)
------------
<<context:>> <<text>> | <<altText>> [<<options>>]
<<context:>> <<text>> | <<altText>> [<<options>>]
  ...
  ...

# <<next lesson title>>
## <<next lesson description>>
  ...
  ...
```

### Course level:
- pre A1
- pre A1 / A1
- A1
- A1 / A2
- A2

This is actually a free text field - expand as you see fit - B1, B2, etc. \
This field is mandatory.

### Course targetAgeGroups:
- junior
- teenager
- adult
- senior

This is an array of enum strings and entries must match exactly. \
This field is optional.

### Course sortOrder
- 0..<1000: Junior
- 1000..<2000: Teenager
- 2000..<3000: Adult
- 3000..<4000: Senior

This is an integer field. Ranges are for guidance only. Built in courses increment in tens. \
This field is optional.

### Course / Lesson / Exercise options:

Options at course level apply to all lessons. \
Options at lesson level apply to all exercises within that lesson. \
Options at exercise level apply to that exercise only.

- do-not-show-learning-text - don't show learning text
- do-not-show-native-text - don't show translated text
- do-not-show-attempts - don't show number of attempts
- low-asr-confidence* - lower the speech recognition threshold by 25%
- very-low-asr-confidence* - lower the speech recognition threshold by 50%
- always-pass-asr* - ignore speech recognition threshold - text not important
- use-male-voice - use a male voice for text to speech
- use-female-voice - use a female voice for text to speech

This is an array of enum strings and entries must match exactly. \
This field is optional.

### Exercises:

- context: Speaker or some other context.
- text: Text of the lesson.
- altText*: An alternative form of exercise.
- options: A list of options associated with the exercise.

Context, altText and options are optional.

### \* Automatic Speech Recognition (ASR)

There are at least three problems with ASR which can affect your courses.

- ASR is too good and can often make sense of total rubbish!

  - No solution here other than to listen to your recording playback! \
    Your ears are the best judge!

- ASR often uses a different form of phrase - Often (but not always) recognises "one, two, three" as "123".

  - Use the altText option. i.e. say your exercise text includes a number in text form, then also include a variation of the same text using digits for numbers in the altText field.

  - Talksy checks response against both the text and altText fields.

- ASR often mixes up words that sound the same (their vs. there) or sound similar in fast speech.

  - Use the low-asr-confidence or very-low-asr-confidence options. In this instance the learner will never achieve 100% but will be able to continue with the lesson.

For exercises with no learning value (e.g. "Oh" in a response) use the always-pass-asr option. The exercise will pass no matter how the learner responds. Similar to 3 above, the learner will never achieve 100% but will be able to continue with the lesson




## Procedure

- Copy the ***`Advanced`*** folder to your Mac or PC.

- Create a directory for your new course. Change to this directory

- Create your course in your native language using Talksy's text format.

 - This file should be named ***`<prefix>_<languageCode>.txt`***. \
  eg. ***`new-arrival_en-GB.txt`***

- Translate your text to your chosen learning language. You may do this by hand or you can request your preferred AI model to do so.

  - The prompt I used to create the built in courses, ***`prompt-lessons-text.txt`***, is included in the prompts directory. This text file ***must*** be edited to suit your chosen learning language(s).

  - This new file should also be named ***`<prefix>_<languageCode>.txt`***. \
    eg. ***`new-arrival_es-ES.txt`***

  - Repeat this step for any other languages you choose to support with this course.

- Use the python script ***`lessons-join.py`*** to create actual lessons json files.

  - This will create a ***`Lessons`*** directory populated with one json file per lesson from your text files.

- You need to create a ***`courses.json`*** file. This is a relatively simple file and can be created by hand. Given the potential large number of courses (20 in my case) that can use the same lessons files, I typically use AI to generate it.

  - The prompt I used to create the built in courses, ***`prompt-courses.txt`***, is included in the prompts directory. This text file ***must*** be edited to suit your chosen learning language(s).

  - Copy the ***`courses.json`*** file to your new course directory.

- You now need to add a vocabulary to each lesson. I typically use AI to generate it.

  - The prompt I used to generate vocabularies ***`prompt-vocabulary.txt`*** is included in the prompts directory. Again, this text file ***must*** be edited to suit your chosen learning language(s).

  - Copy and paste your results into the individual json lessons files.

### Alternative Procedure

- Create a directory for your new course. Change to this directory

- Create your course in your native language using Talksy's text format.

- Translate and generate your lessons (including vocabularies) directly using your preferred AI model. The prompt, ***`prompt-lessons-json.txt`***, is included in the prompts directory. This text file ***must*** be edited to suit your chosen learning language(s).

- Create a ***`Lessons`*** subfolder and copy your lesson files to it.

- You will need to create a ***`courses.json`*** file. Use the procedure above to do so.

### Checking Your Translations

It's much easier to check translations using Talksy's text format. \
There are several ways to achieve this:

- Use alternative AI models to do translations and compare results.

- Using the Talksy text format, paste your translated text into Google Translate (or any other translation engine) and read the text back in your native language.

  - Caution: Some AI models can mix languages! \
    Google Translate is happy to translate such a hybrid!

- Find a native speaker - the only way really!

### Finishing Up

Copy your new course back to your iPhone.
AirDrop is the most convenient.

Once on the iPhone, use the ***`Files`*** app to move your new course to the ***`External Courses`*** folder in Talksy's documents folder.


<div style="page-break-before:always">&nbsp;</div>
<p></p>


# Package Contents

This directory includes:
- bin - A collection of useful python scripts used in course creation.
- courses - A complete json courses for reference.
- prompts - AI prompts used in course creation.
- schemas - Json schemas for course and lesson files.
-  LICENSE - GPL License.
- README.md - This file.

NB: Prompts and schema files ***must*** be edited for your language choices. As delivered they mandate en-GB, fr-FR, de-DE, it-IT and es-ES. It's relatively easy to replace the existing language choices.

## Bin Directory Contents

Python package dependencies:
- docx
- jsonschema
- json-source-map
- PyQt6

Note: Each script takes a help (-h) argument.

### Course development

- lessons-viewer.py

  - Display a lessons file with word list words highlighted in green.

- wordlist-matcher.py

  - Match one or more word list files against one or more phrases files and
    output a CSV with columns: source_wordlist, word, count.

- wordlist-monitor.py

  - Monitor one or more word list files against one or more phrases files and
    show matches in a window. Window updates as you edit.

A word list file is a simple text file with one word per line. E.g. the 1000 most common words in English. Useful in ensuring maximum coverage of most commonly used words in a language.

### Course creation

- lessons-join.py

  - Takes one or more Talksy text files and generates the numbered lesson JSON
    files (Lessons/001.json, 002.json, ...) for that course.

- lessons-split.py

  - Generates a Talksy text format file for one or more languages from a
    course directory.

- validate-json.py

  - Validate JSON file(s) against a JSON Schema, with
    line/column-accurate, human-readable error messages.

### Misc

- generate-course-docs.py

  - Generate formatted Word documents from a Talksy course directory.
