#!/usr/bin/env python3
"""
reddit_webscraper.py
Usage: python reddit_webscraper.py <subreddit>

Scrapes the latest 10 posts from old.reddit.com/r/<subreddit>/new
Includes first 5 top-level comments and immediate replies (one level deep)
Uses Playwright for reliability and proper rendering
"""
import sys
import time
import json
import asyncio
from playwright.async_api import async_playwright

BASE_URL = "https://old.reddit.com/r/{}/new/"
POST_LIMIT = 10
COMMENT_LIMIT = 5
DELAY_MS = (500, 1000)  # milliseconds


async def polite_sleep():
    """Add delay to be polite to Reddit servers"""
    import random
    await asyncio.sleep(random.uniform(DELAY_MS[0]/1000, DELAY_MS[1]/1000))


async def extract_posts(page, subreddit):
    """Extract latest posts from subreddit"""
    url = BASE_URL.format(subreddit)
    
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        
        # Check if subreddit exists
        if response.status == 404 or "there doesn't seem to be anything here" in await page.content():
            raise Exception(f"Subreddit r/{subreddit} not found or is private")
        
        if response.status != 200:
            raise Exception(f"Failed to load subreddit (status={response.status})")
            
    except Exception as e:
        raise Exception(f"Error accessing r/{subreddit}: {str(e)}")
    
    posts = []
    things = await page.locator("div.thing[data-type='link']").all()
    
    for thing in things[:POST_LIMIT]:
        try:
            # Extract title and URL
            title_el = thing.locator("a.title").first
            title = await title_el.inner_text()
            url_post = await title_el.get_attribute("href")
            
            if url_post and url_post.startswith("/"):
                url_post = "https://old.reddit.com" + url_post
            
            # Extract author
            author = None
            author_el = thing.locator("a.author").first
            if await author_el.count() > 0:
                author = await author_el.inner_text()
            
            # Extract upvotes (score)
            upvotes = None
            score_el = thing.locator("div.score").first
            if await score_el.count() > 0:
                score_text = await score_el.inner_text()
                if score_text and score_text not in ("•", ""):
                    try:
                        upvotes = int(score_text.replace(',', ''))
                    except ValueError:
                        pass
            
            # Extract posted_at timestamp
            posted_at = None
            time_el = thing.locator("time").first
            if await time_el.count() > 0:
                posted_at = await time_el.get_attribute("datetime")
            
            posts.append({
                "title": title,
                "author": author,
                "upvotes": upvotes,
                "url": url_post,
                "posted_at": posted_at
            })
            
        except Exception as e:
            print(f"Warning: Failed to extract post data: {e}")
            continue
    
    return posts


async def extract_comments(page, post_url):
    """Extract top-level comments and their immediate replies"""
    try:
        await page.goto(post_url, wait_until="domcontentloaded", timeout=15000)
        await polite_sleep()
    except Exception as e:
        print(f"Warning: Failed to load post {post_url}: {e}")
        return []
    
    comments = []
    
    # Get all top-level comments (direct children of .sitetable.nestedlisting)
    comment_divs = await page.locator(".sitetable.nestedlisting > .thing.comment").all()
    
    for div in comment_divs[:COMMENT_LIMIT]:
        try:
            # Skip deleted/removed comments
            author = await div.get_attribute("data-author")
            if not author or author in ["[deleted]", "[removed]"]:
                continue
            
            # Extract comment body
            body = None
            body_el = div.locator(".usertext-body").first
            if await body_el.count() > 0:
                body = await body_el.inner_text()
                body = body.strip() if body else None
            
            # Extract upvotes
            upvotes = None
            score_el = div.locator("span.score").first
            if await score_el.count() > 0:
                score_text = await score_el.inner_text()
                if score_text and score_text not in ("•", ""):
                    try:
                        # Handle format like "5 points" or just "5"
                        upvotes = int(score_text.split()[0].replace(',', ''))
                    except (ValueError, IndexError):
                        pass
            
            # Extract timestamp
            created_at = None
            time_el = div.locator("time").first
            if await time_el.count() > 0:
                created_at = await time_el.get_attribute("datetime")
            
            # Extract immediate replies (one level deep)
            replies = []
            child_divs = await div.locator("> .child > .sitetable > .thing.comment").all()
            
            for child in child_divs:
                try:
                    rauthor = await child.get_attribute("data-author")
                    if not rauthor or rauthor in ["[deleted]", "[removed]"]:
                        continue
                    
                    rbody = None
                    rbody_el = child.locator(".usertext-body").first
                    if await rbody_el.count() > 0:
                        rbody = await rbody_el.inner_text()
                        rbody = rbody.strip() if rbody else None
                    
                    rupvotes = None
                    rscore_el = child.locator("span.score").first
                    if await rscore_el.count() > 0:
                        rscore_text = await rscore_el.inner_text()
                        if rscore_text and rscore_text not in ("•", ""):
                            try:
                                rupvotes = int(rscore_text.split()[0].replace(',', ''))
                            except (ValueError, IndexError):
                                pass
                    
                    rcreated_at = None
                    rtime_el = child.locator("time").first
                    if await rtime_el.count() > 0:
                        rcreated_at = await rtime_el.get_attribute("datetime")
                    
                    replies.append({
                        "author": rauthor,
                        "body": rbody,
                        "upvotes": rupvotes,
                        "created_at": rcreated_at
                    })
                except Exception as e:
                    print(f"Warning: Failed to extract reply: {e}")
                    continue
            
            comments.append({
                "author": author,
                "body": body,
                "upvotes": upvotes,
                "created_at": created_at,
                "replies": replies
            })
            
        except Exception as e:
            print(f"Warning: Failed to extract comment: {e}")
            continue
    
    return comments


async def scrape_subreddit(subreddit):
    """Main scraping function"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )
        page = await context.new_page()
        
        try:
            print(f"Fetching posts from r/{subreddit}...")
            posts = await extract_posts(page, subreddit)
            print(f"Found {len(posts)} posts. Extracting comments...")
            
            results = []
            for idx, post in enumerate(posts, 1):
                print(f"Processing post {idx}/{len(posts)}: {post['title'][:50]}...")
                await polite_sleep()
                comments = await extract_comments(page, post["url"])
                post["comments"] = comments
                results.append(post)
            
            # Save results
            data = {
                "subreddit": subreddit,
                "scraped_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "results": results
            }
            
            with open("reddit_results.json", "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            
            print(f"\n✓ Successfully scraped {len(results)} posts")
            print(f"✓ Data saved to reddit_results.json")
            
        except Exception as e:
            print(f"\n✗ Error: {e}")
            sys.exit(1)
        finally:
            await browser.close()


def main():
    if len(sys.argv) < 2:
        print("Usage: python reddit_webscraper.py <subreddit>")
        print("Example: python reddit_webscraper.py python")
        sys.exit(1)
    
    subreddit = sys.argv[1].strip().replace("r/", "")
    asyncio.run(scrape_subreddit(subreddit))


if __name__ == "__main__":
    main()