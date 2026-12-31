# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/nes0/new-bbms/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                            |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|---------------------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| apps/access/activity.py                                         |       68 |        0 |       20 |        1 |     99% | 122-\>124 |
| apps/access/admin.py                                            |      292 |       30 |       54 |        9 |     88% |87-88, 123-124, 135, 142-143, 152, 159-161, 165-\>169, 256, 259-261, 265, 269, 273, 278, 282, 286, 290-294, 298-300, 301-\>303, 355, 396, 434-\>441 |
| apps/access/api\_v2.py                                          |      343 |       17 |      124 |       10 |     94% |70-72, 75-76, 78, 97, 177, 203-\>205, 232-\>234, 363, 371-372, 397-398, 409-410, 420, 441 |
| apps/access/attendance.py                                       |      141 |        0 |       40 |        3 |     98% |67-\>70, 123-\>exit, 134-\>137 |
| apps/access/decisions.py                                        |       99 |        3 |       44 |        3 |     96% |34, 58-\>64, 94, 138 |
| apps/access/firmware.py                                         |       70 |        4 |       30 |        5 |     91% |34, 39, 48, 62, 90-\>exit |
| apps/access/fobs.py                                             |      112 |        2 |       44 |        3 |     97% |152, 187, 209-\>exit |
| apps/access/forms.py                                            |       37 |        2 |        8 |        3 |     89% |35, 46, 61-\>exit |
| apps/access/models.py                                           |      155 |        3 |       20 |        2 |     97% |102, 103-\>exit, 182, 218 |
| apps/access/screen.py                                           |       56 |        2 |       14 |        1 |     96% |32-33, 95-\>97 |
| apps/billing/admin.py                                           |       89 |       10 |        4 |        1 |     88% |56, 74-75, 84-85, 89-92, 118, 128-129 |
| apps/billing/billing.py                                         |      277 |       15 |       96 |       14 |     92% |150-151, 157, 164-165, 242, 251-\>253, 262, 286, 298-\>284, 300-\>284, 361-362, 393, 396, 420, 433, 482 |
| apps/billing/checks.py                                          |       19 |        1 |        8 |        3 |     85% |10-\>17, 17-\>25, 26 |
| apps/billing/emails.py                                          |       57 |        6 |       12 |        3 |     87% |72-73, 84-85, 87-88 |
| apps/billing/gocardless.py                                      |      223 |       41 |       46 |        3 |     79% |62-64, 76-77, 81-100, 104-107, 110-122, 125, 128, 132-154, 269, 319-326, 333-\>331, 350, 353, 356, 359, 384 |
| apps/billing/jobs.py                                            |       64 |        3 |       22 |        1 |     95% |55-56, 76-\>78, 95 |
| apps/billing/management/commands/process\_gocardless\_events.py |        9 |        9 |        0 |        0 |      0% |      1-14 |
| apps/billing/membership.py                                      |      191 |        8 |       70 |        7 |     94% |91-\>93, 97, 108-109, 113-115, 124, 186-\>exit, 209, 261 |
| apps/billing/models.py                                          |       69 |        2 |        0 |        0 |     97% |  103, 125 |
| apps/billing/views.py                                           |      208 |       21 |       58 |       15 |     86% |99-100, 121, 123, 126-127, 142, 148-149, 151-152, 166, 173-174, 210, 214, 257, 275-276, 287-\>289, 303, 306, 325-\>342 |
| apps/billing/webhooks.py                                        |      181 |       11 |       68 |       13 |     90% |49, 56, 60-\>62, 62-\>64, 70-73, 141, 166, 176, 179, 196-\>195, 202, 228-\>221, 239-\>252 |
| apps/core/admin.py                                              |       14 |        1 |        0 |        0 |     93% |        16 |
| apps/core/checks.py                                             |       14 |        0 |        8 |        1 |     95% |   27-\>38 |
| apps/core/management/commands/seed\_demo.py                     |      249 |        1 |       90 |        3 |     99% |414, 542-\>545, 790-\>793 |
| apps/core/middleware.py                                         |       39 |        1 |       10 |        1 |     96% |        81 |
| apps/core/models.py                                             |       12 |        1 |        0 |        0 |     92% |        20 |
| apps/core/policies.py                                           |       13 |        1 |        2 |        1 |     87% |        20 |
| apps/core/views.py                                              |       93 |        3 |       28 |        1 |     97% |43-44, 119 |
| apps/discord/admin.py                                           |       15 |        3 |        2 |        0 |     82% |     17-19 |
| apps/discord/checks.py                                          |        8 |        1 |        2 |        1 |     80% |        11 |
| apps/discord/client.py                                          |      197 |       25 |       44 |        9 |     84% |93, 128-129, 131-132, 135-139, 187, 225-229, 233-234, 258, 292-\>294, 297-\>299, 304-308, 319, 325 |
| apps/discord/linking.py                                         |      129 |       12 |       38 |        5 |     90% |90, 141-142, 166, 171-\>173, 185, 198-199, 210-213, 217 |
| apps/discord/management/commands/sync\_discord.py               |       10 |        2 |        2 |        1 |     75% |     11-12 |
| apps/discord/views.py                                           |       62 |        2 |       10 |        1 |     96% |     41-42 |
| apps/equipment/admin.py                                         |      326 |       17 |      102 |       19 |     90% |68-\>70, 74-75, 289-\>301, 294, 335, 336-\>338, 359-\>380, 395-399, 460, 470-\>474, 503, 514, 515-\>525, 524, 556-\>559, 561, 563-\>567, 565-566, 568-\>exit, 571-\>573, 577 |
| apps/equipment/api\_v2.py                                       |      194 |        5 |       66 |        6 |     96% |203, 209-\>215, 260, 316, 318, 321 |
| apps/equipment/device\_api.py                                   |       40 |        2 |       16 |        2 |     93% |    41, 48 |
| apps/equipment/lifetime.py                                      |       46 |        1 |        4 |        2 |     94% |46, 57-\>72 |
| apps/equipment/management/commands/tidy\_equipment\_sessions.py |        7 |        7 |        0 |        0 |      0% |      7-17 |
| apps/equipment/models.py                                        |      254 |        7 |       12 |        0 |     97% |260, 348, 366, 386, 415, 431, 453 |
| apps/equipment/pages.py                                         |      152 |        2 |       66 |        3 |     98% |145, 215-\>224, 271 |
| apps/equipment/photos.py                                        |       45 |        4 |        8 |        4 |     85% |38, 42, 44, 48, 64-\>67 |
| apps/equipment/rules.py                                         |      193 |        6 |       72 |        6 |     95% |159, 208, 210, 218, 223, 266 |
| apps/equipment/views.py                                         |      107 |        1 |       24 |        1 |     98% |       135 |
| apps/expenses/claims.py                                         |      115 |        2 |       26 |        3 |     96% |88, 99, 158-\>exit |
| apps/expenses/views.py                                          |      105 |        3 |       24 |        3 |     95% |46, 124, 148 |
| apps/finance/management/commands/import\_payouts.py             |       34 |       10 |       12 |        4 |     61% |36-39, 42-45, 49, 51 |
| apps/finance/models.py                                          |      108 |        5 |        0 |        0 |     95% |34, 103, 125, 156, 186 |
| apps/finance/money.py                                           |      112 |        3 |       30 |        2 |     96% |135-136, 191 |
| apps/finance/payouts.py                                         |       95 |        4 |       30 |        3 |     94% |58, 118-\>124, 134, 173-174 |
| apps/finance/statements.py                                      |      268 |       12 |      106 |        8 |     95% |109-110, 131, 137, 303, 359, 391, 396, 399-\>408, 432-434, 461 |
| apps/finance/views.py                                           |      363 |       28 |       98 |       17 |     89% |115, 194, 202, 204, 206, 354, 368-\>370, 371, 374, 376-377, 402, 451-\>454, 491-\>493, 494, 497, 518-\>532, 525, 545-566 |
| apps/firewatch/admin.py                                         |       23 |        1 |        0 |        0 |     96% |        19 |
| apps/firewatch/api.py                                           |       75 |       10 |       28 |        8 |     83% |58, 69, 78, 92, 94, 110-111, 114, 119, 121 |
| apps/firewatch/models.py                                        |       52 |        3 |        0 |        0 |     94% |33, 80, 108 |
| apps/firewatch/rules.py                                         |      164 |        6 |       54 |        6 |     94% |123, 162, 199, 201, 203, 255 |
| apps/firewatch/views.py                                         |       22 |        1 |        8 |        1 |     93% |        25 |
| apps/group\_email/admin.py                                      |       36 |        1 |        2 |        1 |     95% |        27 |
| apps/group\_email/audiences.py                                  |       87 |        5 |       42 |        4 |     93% |77, 79, 81, 135, 147 |
| apps/group\_email/models.py                                     |       67 |        6 |       20 |        5 |     87% |70, 77, 85, 89, 93, 116 |
| apps/group\_email/sending.py                                    |       49 |        9 |        8 |        2 |     81% |46, 49-51, 73-75, 78-79 |
| apps/group\_email/views.py                                      |       33 |        2 |       14 |        2 |     91% |    37, 41 |
| apps/legacy/importer.py                                         |      943 |       74 |      394 |       47 |     91% |148, 197-\>exit, 287-288, 296-297, 303-304, 319, 360-361, 373-\>372, 396-397, 439-440, 457-458, 485, 518-\>exit, 528, 598, 688-689, 732, 767-768, 770-771, 778, 783-784, 811-812, 816-817, 855, 863, 898-899, 901, 921-923, 932-\>exit, 942-943, 958-959, 1035-1036, 1039-1040, 1065-1067, 1106-1107, 1119-1120, 1140-1142, 1155, 1167, 1233-\>1230, 1245-\>1239, 1260, 1285-\>1284, 1360, 1375-1377, 1429-1430, 1432-1433, 1461-\>1449, 1495-1496, 1509, 1530-\>1537, 1557 |
| apps/legacy/management/commands/import\_legacy.py               |       48 |       48 |       14 |        0 |      0% |     18-92 |
| apps/legacy/management/commands/refresh\_shadow.py              |       88 |        3 |       20 |        3 |     94% |54-55, 62, 81-\>87 |
| apps/legacy/photos.py                                           |       58 |        6 |       14 |        3 |     88% |42-44, 66, 72, 84 |
| apps/legacy/shadow.py                                           |       35 |       13 |        8 |        0 |     56% |31-36, 47-54 |
| apps/legacy/source.py                                           |      108 |       16 |       42 |        4 |     87% |27, 34-51, 55-57, 60-62, 84, 143-\>135, 151-\>exit, 162 |
| apps/members/account\_forms.py                                  |       80 |        1 |       20 |        1 |     98% |        34 |
| apps/members/account\_views.py                                  |      171 |        5 |       40 |        2 |     97% |147, 215-217, 281 |
| apps/members/admin.py                                           |      283 |        8 |       76 |        6 |     96% |207, 321, 345, 382, 468-\>470, 483-484, 497-498 |
| apps/members/checks.py                                          |       22 |        1 |        6 |        1 |     93% |        45 |
| apps/members/email\_confirmation.py                             |       60 |        2 |       12 |        3 |     93% |81, 93, 98-\>100 |
| apps/members/forms.py                                           |       98 |        0 |       22 |        1 |     99% |   81-\>92 |
| apps/members/hashers.py                                         |       31 |        7 |        0 |        0 |     77% |32, 36-37, 53-54, 58, 61 |
| apps/members/induction\_course.py                               |       96 |        3 |       22 |        3 |     95% |102, 146, 163 |
| apps/members/management/commands/rotate\_id\_document\_key.py   |       12 |        1 |        2 |        1 |     86% |        17 |
| apps/members/models.py                                          |      264 |        6 |       10 |        1 |     97% |23, 296, 432, 456, 472, 486 |
| apps/members/test\_induction.py                                 |      245 |        1 |       32 |        1 |     99% |       203 |
| apps/moodle/checks.py                                           |       17 |        2 |        6 |        0 |     91% |     29-30 |
| apps/moodle/client.py                                           |      114 |        2 |       20 |        1 |     98% |  152, 165 |
| apps/moodle/completion.py                                       |       97 |       11 |       38 |        3 |     85% |82-83, 105-113, 123-\>118 |
| apps/moodle/management/commands/check\_moodle\_completions.py   |       14 |        1 |        4 |        1 |     89% |        14 |
| apps/moodle/models.py                                           |        9 |        1 |        0 |        0 |     89% |        18 |
| apps/moodle/oidc.py                                             |       18 |        1 |        6 |        1 |     92% |        42 |
| apps/notifications/admin.py                                     |       16 |        1 |        0 |        0 |     94% |        18 |
| apps/notifications/models.py                                    |       31 |        2 |        0 |        0 |     94% |    33, 52 |
| apps/notifications/push.py                                      |       90 |        2 |       14 |        2 |     96% |   87, 169 |
| apps/notifications/views.py                                     |      101 |        2 |       12 |        1 |     97% |56-\>59, 123-124 |
| apps/payments/admin.py                                          |      141 |       13 |       16 |        3 |     89% |44, 68, 77-78, 96-\>100, 113, 117, 130-131, 137-139, 164, 175 |
| apps/payments/cards.py                                          |      165 |       50 |       42 |        7 |     64% |67-69, 91-105, 108-112, 117-142, 156-159, 183-187, 191-192, 225, 267-273, 277-278, 282-\>280, 301, 310 |
| apps/payments/checkout.py                                       |      169 |       15 |       66 |        9 |     90% |54-\>52, 76, 112, 146, 160-161, 224, 232-233, 240, 286-290, 301 |
| apps/payments/checks.py                                         |       15 |        1 |        6 |        3 |     81% |10-\>14, 14-\>22, 28 |
| apps/payments/forms.py                                          |      109 |        5 |       36 |        6 |     92% |70, 75, 77, 80, 111, 157-\>159 |
| apps/payments/models.py                                         |      148 |        5 |        6 |        1 |     96% |120, 126, 164, 202, 220 |
| apps/payments/paypal.py                                         |       65 |        2 |        8 |        0 |     97% |   143-144 |
| apps/payments/paypal\_ipn.py                                    |      207 |       17 |       98 |       16 |     88% |48-49, 94, 102, 122-\>124, 152-\>156, 159, 168, 169-\>171, 199, 201, 204, 212-\>214, 275, 290-294, 295-\>302, 319, 325 |
| apps/payments/services.py                                       |      140 |        5 |       40 |        6 |     94% |74, 119, 171, 190, 252, 254-\>261, 258-\>261 |
| apps/payments/views.py                                          |      266 |       25 |       60 |        6 |     89% |167-168, 186-187, 199-200, 217-218, 223-224, 238, 263-264, 275-285, 290-291, 353, 374, 424-427 |
| apps/profiles/admin.py                                          |      115 |        8 |       16 |        2 |     91% |46, 59, 82-86, 121 |
| apps/profiles/forms.py                                          |       53 |        1 |        8 |        1 |     97% |        90 |
| apps/profiles/models.py                                         |       55 |        3 |       10 |        1 |     94% |44, 61, 86 |
| apps/profiles/photos.py                                         |      100 |        3 |       22 |        4 |     94% |45, 51, 98, 115-\>exit |
| apps/profiles/views.py                                          |      153 |        9 |       54 |        7 |     92% |55-56, 91, 93, 97, 99, 119, 240, 258 |
| apps/proposals/admin.py                                         |       64 |        1 |       14 |        2 |     96% |83-\>85, 94 |
| apps/proposals/models.py                                        |       86 |        1 |       10 |        0 |     99% |       140 |
| apps/proposals/voting.py                                        |      114 |        6 |       42 |        6 |     92% |50, 102, 109-\>115, 113-114, 130, 156, 180-\>179 |
| apps/shadow/compare.py                                          |      320 |        7 |      138 |        5 |     97% |81-82, 93, 113, 116-117, 319-\>318, 447-\>449, 512 |
| apps/shadow/middleware.py                                       |       46 |        3 |        8 |        1 |     93% | 34, 69-70 |
| apps/shadow/models.py                                           |       41 |        3 |        0 |        0 |     93% |38, 58, 79 |
| apps/shadow/rehearse.py                                         |       44 |        3 |       10 |        2 |     87% | 58-59, 77 |
| apps/signin/admin.py                                            |       29 |        1 |        2 |        0 |     97% |        20 |
| apps/signin/middleware.py                                       |       34 |        1 |       16 |        1 |     96% |        40 |
| apps/signin/models.py                                           |       31 |        4 |        0 |        0 |     87% |27, 45, 49, 60 |
| apps/signin/throttle.py                                         |       34 |        0 |        8 |        1 |     98% | 68-\>exit |
| apps/signin/two\_factor.py                                      |       61 |        3 |       14 |        3 |     92% |30, 59, 73 |
| apps/signin/views.py                                            |      125 |        3 |       36 |        4 |     96% |35, 79, 81, 84-\>110 |
| apps/site\_settings/admin.py                                    |       77 |        2 |       16 |        2 |     96% |   57, 100 |
| apps/site\_settings/models.py                                   |      103 |        2 |       12 |        1 |     97% |366-\>368, 395, 420 |
| apps/storage/admin.py                                           |      283 |       12 |       64 |        9 |     93% |83-\>exit, 86, 92, 115, 117, 119, 280-\>286, 283, 306-307, 359-360, 390-391 |
| apps/storage/models.py                                          |      104 |        1 |        0 |        0 |     99% |       203 |
| apps/storage/rules.py                                           |      255 |        8 |       86 |        9 |     95% |55, 119, 162, 221, 355, 395, 441, 443, 452-\>438 |
| apps/storage/views.py                                           |       59 |        4 |       10 |        3 |     90% |63-\>67, 66, 96-97, 101 |
| apps/vouching/models.py                                         |       39 |        3 |        0 |        0 |     92% |35, 57, 68 |
| apps/vouching/vouching.py                                       |      115 |        1 |       34 |        1 |     99% |       101 |
| bbms/asgi.py                                                    |        4 |        4 |        0 |        0 |      0% |     10-16 |
| bbms/settings.py                                                |      125 |       19 |       10 |        4 |     81% |46, 161, 227, 347-364 |
| bbms/wsgi.py                                                    |        4 |        4 |        0 |        0 |      0% |     10-16 |
| **TOTAL**                                                       | **18030** |  **884** | **4066** |  **448** | **94%** |           |

164 files skipped due to complete coverage.


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/nes0/new-bbms/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/nes0/new-bbms/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/nes0/new-bbms/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/nes0/new-bbms/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fnes0%2Fnew-bbms%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/nes0/new-bbms/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.