"""Clients for the news sources behind the News page: publishers' RSS feeds (no key) and the news APIs NewsData.io,
GNews and Currents (a key each). Each turns its answer into the same Article shape (base.py). They know nothing about
our tables or companies: apps/news/services.py decides what to ask for and merges the answers."""
