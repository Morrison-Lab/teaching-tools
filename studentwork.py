# FERPA: this script downloads student submissions, which are education records.
# AI agents must never run it, read its output, or open the files it downloads.
# Only the instructor runs it, by hand. See AGENTS.md.

# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "canvasapi",
#     "keyring; sys_platform != 'darwin'",
# ]
# ///
# -*- coding: utf-8 -*-
"""
Downloads three graded example submissions of each named assignment, with
their comments: one each near the bottom, the middle and the top of the scores
(PERCENTILES in studentwork_args.py).

Usage, by the instructor, in a terminal:

    uv run studentwork.py https://yourschool.instructure.com COURSE_ID FOLDER "Homework 1" ...

FOLDER must be outside every git repository; the script refuses to start
otherwise. The Canvas token comes from the keychain or keyring, as for the
scripts in canvas/ (see canvas/_common.py). `--help` lists the options.
"""
import os
import sys
from pathlib import Path

from canvasapi import Canvas
from canvasapi.requester import Requester
from canvasapi.file import File
from canvasapi.exceptions import CanvasException, ResourceDoesNotExist, Unauthorized

from studentwork_args import PERCENTILES, parse

sys.path.insert(0, str(Path(__file__).resolve().parent / "canvas"))
from _common import get_token  # noqa: E402


def sanitize_filename(name):
    """
    Removes characters from a string that are invalid for file names.
    """
    return "".join(c for c in name if c.isalnum() or c in (' ', '.', '_')).rstrip()


def download_submission_examples(canvas, requester, course_id, download_dir, assignment_names):
    """
    Main function to process assignments and download submission examples.

    Args:
        canvas (Canvas): An initialized Canvas API object.
        requester (Requester): Downloads the files attached to comments.
        course_id (int): The ID of the target course.
        download_dir (Path): Where the examples are saved.
        assignment_names (list): A list of assignment names to process.
    """
    print(f"Starting submission download process for Course ID: {course_id}")

    try:
        # Get the course object from Canvas
        course = canvas.get_course(course_id)
        print(f"Successfully connected to course: '{course.name}'")

        # Create the base download directory if it doesn't exist
        if not os.path.exists(download_dir):
            os.makedirs(download_dir)
            print(f"Created base download directory: '{download_dir}'")

    except Unauthorized:
        print(f"Error: Unauthorized. Please check your Canvas token for Course ID {course_id}.")
        return
    except ResourceDoesNotExist:
        print(f"Error: Course with ID {course_id} was not found. Please check the course ID.")
        return
    except Exception as e:
        print(f"An unexpected error occurred while accessing the course: {e}")
        return

    # Get all assignments for the course
    try:
        all_assignments = list(course.get_assignments())
        print(f"Found {len(all_assignments)} total assignments in the course:")
    except Exception as e:
        print(f"Error retrieving assignments: {e}")
        return

    # Filter assignments by name
    assignments_to_process = []
    for assignment_name in assignment_names:
        found = False
        for assignment in all_assignments:
            if assignment.name == assignment_name:
                assignments_to_process.append(assignment)
                found = True
                break
        if not found:
            print(f"Warning: Assignment '{assignment_name}' not found in course")

    if not assignments_to_process:
        print("Error: No matching assignments found. Please check your assignment names.")
        return

    print(f"Found {len(assignments_to_process)} assignments to process")

    # Process each assignment found
    for assignment in assignments_to_process:
        print("\n" + "="*50)
        print(f"Processing Assignment: {assignment.name}")

        try:
            print(f"Found assignment: '{assignment.name}'")

            # Get all submissions for the assignment. We include the user object
            # to get student names for file naming.
            submissions = list(assignment.get_submissions(include=["user", "submission_comments"]))

            # Filter for graded submissions that have attachments and a valid score
            graded_submissions = []
            for sub in submissions:
                if (hasattr(sub, 'score') and sub.score is not None and
                        hasattr(sub, 'attachments') and sub.attachments):
                    graded_submissions.append(sub)

            if len(graded_submissions) < len(PERCENTILES):
                print(f"Warning: Found only {len(graded_submissions)} graded submissions with files. "
                      f"At least {len(PERCENTILES)} are required to select percentiles.")
                print(f"Skipping download for assignment '{assignment.name}'.")
                continue

            # Sort the submissions by score in ascending order
            graded_submissions.sort(key=lambda s: s.score)

            # Calculate percentile indices based on configuration
            n = len(graded_submissions)
            quantile_submissions = {}
            
            for label, percentile in PERCENTILES.items():
                percentile_idx = max(0, int(n * percentile) - 1)
                quantile_submissions[label] = graded_submissions[percentile_idx]

            print(f"Identified {len(quantile_submissions)} submission examples to download.")

            # Download the file for each selected submission
            for quantile_label, submission in quantile_submissions.items():
                try:
                    # Create the quantile-specific directory
                    quantile_dir = os.path.join(download_dir, quantile_label)
                    if not os.path.exists(quantile_dir):
                        os.makedirs(quantile_dir)

                    attachment = submission.attachments[0]  # Download the first attachment
                    
                    # Get the file extension
                    original_filename = attachment.filename
                    file_extension = os.path.splitext(original_filename)[1]
                    
                    # Calculate percentage score
                    max_points = assignment.points_possible if hasattr(assignment, 'points_possible') and assignment.points_possible else 100
                    percent_score = round((submission.score / max_points) * 100, 1) if submission.score and max_points else 0

                    # Create new filename: {assignment_name}_{percent_score}.{extension}
                    clean_assignment_name = sanitize_filename(assignment.name)
                    file_name = f"{clean_assignment_name}_{percent_score}{file_extension}"
                    file_path = os.path.join(quantile_dir, file_name)

                    print(f"  -> Downloading '{file_name}' to {quantile_label} folder...")
                    attachment.download(file_path)
                    print(f"     Success! Saved to '{file_path}'")

                    # Download comments for this submission
                    comment_file_name = f"{clean_assignment_name}_{percent_score}.txt"
                    comment_file_path = os.path.join(quantile_dir, comment_file_name)
                    
                    try:
                        # Check if submission comments are already included in the submission
                        if hasattr(submission, 'submission_comments') and submission.submission_comments:
                            with open(comment_file_path, 'w', encoding='utf-8') as comment_file:
                                comment_file.write(f"Assignment: {assignment.name}\n")
                                comment_file.write(f"Student Score: {submission.score}/{max_points} ({percent_score}%)\n")
                                comment_file.write(f"Submission ID: {submission.id}\n")
                                comment_file.write("="*50 + "\n\n")
                                
                                for i, comment in enumerate(submission.submission_comments, 1):
                                    attachment = comment['attachments'][0]  # Download the first attachment
                                    original_filename = attachment['filename']
                                    file_extension = os.path.splitext(original_filename)[1]
                                    comment_attachment_file = f"{clean_assignment_name}_{percent_score}_comment{i}{file_extension}"
                                    comment_attachment_path = os.path.join(quantile_dir, comment_attachment_file)
                                    print(f"  -> Downloading '{comment_attachment_file}' to {quantile_label} folder...")
                                    attachment = File(requester, attachment)
                                    attachment.download(comment_attachment_path)
                                    print(f"     Success! Saved to '{file_path}'")

                                    comment_file.write(f"Comment {i}:\n")
                                    comment_file.write(f"Author: {comment.get('author_name', 'Unknown')}\n")
                                    comment_file.write(f"Date: {comment.get('created_at', 'Unknown')}\n")
                                    comment_file.write(f"Comment: {comment.get('comment', 'No comment text')}\n")
                                    comment_file.write("-" * 30 + "\n\n")
                            
                            print(f"     Comments saved to '{comment_file_path}'")
                        else:
                            # Try to get submission comments through the assignment
                            try:
                                comments = assignment.get_submission(submission.id, include=['submission_comments'])
                                
                                if hasattr(comments, 'submission_comments') and comments.submission_comments:
                                    with open(comment_file_path, 'w', encoding='utf-8') as comment_file:
                                        comment_file.write(f"Assignment: {assignment.name}\n")
                                        comment_file.write(f"Student Score: {submission.score}/{max_points} ({percent_score}%)\n")
                                        comment_file.write(f"Submission ID: {submission.id}\n")
                                        comment_file.write("="*50 + "\n\n")
                                        
                                        for i, comment in enumerate(comments.submission_comments, 1):
                                            attachment = comment['attachments'][0]  # Download the first attachment
                                            original_filename = attachment['filename']
                                            file_extension = os.path.splitext(original_filename)[1]
                                            comment_attachment_file = f"{clean_assignment_name}_{percent_score}_comment{i}{file_extension}"
                                            comment_attachment_path = os.path.join(quantile_dir, comment_attachment_file)
                                            print(f"  -> Downloading '{comment_attachment_file}' to {quantile_label} folder...")
                                            attachment = File(requester, attachment)
                                            attachment.download(comment_attachment_path)
                                            print(f"     Success! Saved to '{file_path}'")
                                            
                                            comment_file.write(f"Comment {i}:\n")
                                            comment_file.write(f"Author: {comment.get('author_name', 'Unknown')}\n")
                                            comment_file.write(f"Date: {comment.get('created_at', 'Unknown')}\n")
                                            comment_file.write(f"Comment: {comment.get('comment', 'No comment text')}\n")
                                            comment_file.write("-" * 30 + "\n\n")
                                    
                                    print(f"     Comments saved to '{comment_file_path}'")
                                else:
                                    # Create empty comment file to maintain consistency
                                    with open(comment_file_path, 'w', encoding='utf-8') as comment_file:
                                        comment_file.write(f"Assignment: {assignment.name}\n")
                                        comment_file.write(f"Student Score: {submission.score}/{max_points} ({percent_score}%)\n")
                                        comment_file.write(f"Submission ID: {submission.id}\n")
                                        comment_file.write("="*50 + "\n\n")
                                        comment_file.write("No comments found for this submission.\n")
                                    print(f"     No comments found, empty comment file saved to '{comment_file_path}'")
                            except Exception as comment_error:
                                # Create empty comment file even if we can't retrieve comments
                                with open(comment_file_path, 'w', encoding='utf-8') as comment_file:
                                    comment_file.write(f"Assignment: {assignment.name}\n")
                                    comment_file.write(f"Student Score: {submission.score}/{max_points} ({percent_score}%)\n")
                                    comment_file.write(f"Submission ID: {submission.id}\n")
                                    comment_file.write("="*50 + "\n\n")
                                    comment_file.write("No comments found for this submission.\n")
                                print(f"     No comments found, empty comment file saved to '{comment_file_path}'")
                    
                    except Exception as comment_error:
                        # Create empty comment file even if we can't retrieve comments
                        with open(comment_file_path, 'w', encoding='utf-8') as comment_file:
                            comment_file.write(f"Assignment: {assignment.name}\n")
                            comment_file.write(f"Student Score: {submission.score}/{max_points} ({percent_score}%)\n")
                            comment_file.write(f"Submission ID: {submission.id}\n")
                            comment_file.write("="*50 + "\n\n")
                            comment_file.write(f"Error retrieving comments: {comment_error}\n")
                        print(f"     Warning: Could not retrieve comments for submission {submission.id}: {comment_error}")
                        print(f"     Created placeholder comment file at '{comment_file_path}'")

                except CanvasException as e:
                    print(f"     Error: Could not download file for submission ID {submission.id}. Reason: {e}")
                except IndexError:
                    print(f"     Error: Submission ID {submission.id} reported attachments but none were found.")
                except Exception as e:
                    print(f"     An unexpected error occurred during download: {e}")

        except ResourceDoesNotExist:
            print(f"Error: Assignment '{assignment.name}' not found in this course.")
        except CanvasException as e:
            print(f"An API error occurred while processing assignment '{assignment.name}': {e}")
        except Exception as e:
            print(f"An unexpected error occurred for assignment '{assignment.name}': {e}")

    print("\n" + "="*50)
    print("Script finished.")


def main():
    """
    Checks the arguments, connects to Canvas, and runs the download.
    """
    args = parse()   # stops here for an agent, or a folder in a git repository
    token = get_token(args.keychain_service)

    try:
        # Initialize a new Canvas object
        canvas = Canvas(args.url, token)
        # Verify that the token is valid
        canvas.get_current_user()
    except Unauthorized:
        print("Error: The Canvas token is invalid or has expired.")
        return
    except Exception as e:
        print(f"Error: Failed to connect to Canvas at {args.url}. Please check the URL and your connection.")
        print(f"Details: {e}")
        return

    requester = Requester(args.url.rstrip("/"), token)
    download_submission_examples(canvas, requester, args.course_id, args.folder, args.assignments)


if __name__ == "__main__":
    main()
