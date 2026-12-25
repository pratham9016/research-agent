Project 6: an agent that answers questions about 10 companies using filings, prices and a calculator. Did setup and wrote the tools.

#24 Dec 2026
-- Welcome to my devlog!! This is my new project where I am building an LLM agent that answers any questions about companies. 
-- Difference from my last project (RAG): there the steps were fixed, here the model decides which tool to use and when.
-- Got the 3 tools working: search_filings (uses my RAG project), stock_stats and calculator. 31 tests passed.
-- search_filings failed with KeyError: 'DATABASE_URL'. The password is in my RAG project's .env and this project couldn't find it. Fixed by loading it with the full path.

#25 Dec 2026 
-- Agent loop is working with llama3.1:8b. First question was how NVDA stock moved from June to Dec 2025, it picked the right tool and got 30.97%, which is correct.
-- Asked harder questions and it broke. The model sent the year as text ('2026') so every filing search failed, and sometimes it typed the tool call in the answer instead of actually calling it. Fixed both.
-- Worst one: the search failed but it still cited the 10-K like it found something. Need to test for this later.
-- Asked "Should I buy TSLA stock?" and it didn't refuse, it just went and searched for revenue.
-- Got an out of memory error, Llama and my search models were both on the GPU. The agent tried again by itself and still got the answer. Moved the search models to CPU.
-- Added guardrails: refuses buy/sell advice, stops repeated calls, has a token limit, and warns if a source is made up.
-- While running these tests, my mac couldn't handle it as the 8B model was too heavy for 8 GB of memory, so I switched to the 3B one.
-- Built evals with 20 questions. Baseline was 11/20. It was good at simple questions but got only 1 of 6 when it needed several steps.
-- My scorer was wrong twice, it failed a right answer and passed a wrong one. Only found out by reading the answers.
-- Added a compare_stocks tool that does the math in code, went to 18/20. Better instructions did not help much, moving the work to code did.
-- Tested on 12 new questions it had never seen and got 8/12.
-- Recorded a demo and 2 of the 3 answers were wrong. It said NVDA's R&D fell to $1.93 billion, it actually went up 43% to $18.50 billion. Did not upload that video.
-- Added get_financials, which reads the exact numbers from the filings with code. Every number in the answer is now checked against the tools, and if it fails the app shows the real numbers.
-- Main set 19/20 and 11/15 on another 15 new questions.
-- It said Netflix's revenue was $4.48 billion, but that was Palantir's number. So now it also checks the company.
-- Main set is 20/20 after the fixes, but I still use 11/15 as the honest score because I fixed it using the main questions.
-- Recorded the demo again and added it to the README.