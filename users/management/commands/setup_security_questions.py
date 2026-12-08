"""
Management command to ensure every user has 3 security questions assigned.

The forgot-password flow looks up a username and shows that user's security
questions. Users created outside the security-question signup (admin-created
accounts, seeds, test users) have no SecurityAnswer rows, so recovery redirects
them away or dead-ends. This command backfills exactly three questions per user
so the flow can be exercised for anyone.

Answers are hashed the same way the signup and recovery flow hash them
(lowercased, then make_password), so the default answer validates in recovery.
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password

from users.models import SecurityQuestion, SecurityAnswer

User = get_user_model()

# The three questions every user will get. These keys already exist in the
# SecurityQuestion table; if one is missing it is created from QUESTION_CHOICES.
DEFAULT_QUESTION_KEYS = ['pet_name', 'fav_color', 'best_friend']


class Command(BaseCommand):
    help = 'Assigns 3 security questions to every user that does not have them'

    def add_arguments(self, parser):
        parser.add_argument(
            '--default-answer',
            type=str,
            default='test123',
            help='Default answer assigned to users without security questions (default: test123)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be done without making changes',
        )

    def handle(self, *args, **options):
        default_answer = options['default_answer'].strip().lower()
        dry_run = options['dry_run']

        choices = dict(SecurityQuestion.QUESTION_CHOICES)
        questions = []
        for key in DEFAULT_QUESTION_KEYS:
            question, created = SecurityQuestion.objects.get_or_create(
                question_key=key,
                defaults={'question_text': choices.get(key, key.replace('_', ' ').title())},
            )
            questions.append(question)
            if created:
                self.stdout.write(self.style.SUCCESS(f'Created question: {question.question_text}'))

        users = User.objects.all()
        total_users = users.count()
        updated_count = 0
        skipped_count = 0

        self.stdout.write(f'Processing {total_users} users...')

        for user in users:
            existing_ids = set(
                SecurityAnswer.objects.filter(user=user).values_list('question_id', flat=True)
            )
            if len(existing_ids) >= 3:
                skipped_count += 1
                continue

            answers_to_create = []
            for question in questions:
                if question.id in existing_ids:
                    continue
                answers_to_create.append(
                    SecurityAnswer(
                        user=user,
                        question=question,
                        answer_hash=make_password(default_answer),
                    )
                )

            if answers_to_create:
                if dry_run:
                    self.stdout.write(
                        f'  [DRY RUN] Would add {len(answers_to_create)} answers for {user.username}'
                    )
                else:
                    SecurityAnswer.objects.bulk_create(answers_to_create)
                    self.stdout.write(
                        f'  Added {len(answers_to_create)} answers for {user.username}'
                    )
                updated_count += 1

        self.stdout.write('=' * 60)
        self.stdout.write(self.style.SUCCESS('Done.'))
        self.stdout.write(f'  Total users: {total_users}')
        self.stdout.write(f'  Users updated: {updated_count}')
        self.stdout.write(f'  Users already had 3 questions: {skipped_count}')
        if dry_run:
            self.stdout.write(self.style.WARNING('  (DRY RUN - no changes made)'))
        self.stdout.write('=' * 60)