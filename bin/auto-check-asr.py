
import argparse
import subprocess

BIN_DIRECTORY = "."
ASR_DIRECTORY = "./asr"
RECOGNISER = f"{ASR_DIRECTORY}/TalksyASR.app/Contents/MacOS/TalksyASR"

def check_translation(course_directory, language):

    print()
    print()
    print(f"{course_directory} - {language}")
    print("-------------------------------")

    script = f"{ASR_DIRECTORY}/talksy_asr_check.py"
    language_file = f"{course_directory}/{language}.txt"
    csv_file = f"{course_directory}/{language}.csv"

    subprocess.run(["python3.10", script, language, language_file, "--recognizer", RECOGNISER, "--csv", csv_file], check=True)

def main():

    parser = argparse.ArgumentParser(
        description="Talksy ASR tester - MacOS."
    )
    parser.add_argument("course_directory", help="Path to a Talksy course directory")

    args = parser.parse_args()
    course_directory = args.course_directory

    # split lessons

    script = f"{BIN_DIRECTORY}/lessons-split.py"
    subprocess.run(["python3.10", script, course_directory], check=True)

    # check lessons

    check_translation(course_directory, "de-DE")
    check_translation(course_directory, "es-ES")
    check_translation(course_directory, "fr-FR")
    check_translation(course_directory, "it-IT")

if __name__ == "__main__":
    main()