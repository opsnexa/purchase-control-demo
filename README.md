# Purchase Control (demo)

Checks every supplier bill in a purchase register against three things: the purchase order, the goods actually received, and GSTR-2B. It gives one list of what does not match, and which suppliers to call.

This is a demonstration by Opsnexa. All data in `sample_data` is fictional.

## Run it

```bash
pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

Press **Run on sample data**.

## What it checks

| Against | It finds |
|---|---|
| The books themselves | The same bill entered twice (also when the number is typed differently), and bills whose arithmetic does not add up |
| The purchase order | No order quoted, an item that was not ordered, a rate above the order, more billed than ordered |
| Goods received | More billed than received, or nothing received at all |
| GSTR-2B | A bill the supplier has not filed, a value that differs, and a filed bill that is not in the books |

## What it does not do

- It reads four CSV files in its own layout. Exports from accounting software and the GST portal have to be mapped to that layout first; that mapping is the first job in a real project.
- The GSTR-2B sample is a simplified table, not the portal's download format.
- It shows differences. Whether input tax credit can be claimed on a bill is for the business's accountant to decide.
- It has been run only on the fictional sample, not on a real business's data.

## Tests

```bash
python -m pytest
```

The sample has 22 planted problems, listed in `sample_data/answer_key.csv`. The tests prove the check finds exactly those. `python scripts/make_sample_data.py` rebuilds the sample.

Built with the help of AI coding tools.
