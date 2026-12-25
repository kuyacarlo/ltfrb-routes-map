import pandas as pd
import pdfplumber
from pathlib import Path
from enum import Enum, auto

class Action(Enum):
    SKIP = auto()
    COLUMN = auto()

class UVParser:
    def __init__(self, region):
        self.region = region
        self.headers = [
            "route_name",
            "route_status",
            "is_above_consolidation_threshold",
            "region"
        ]

        self.converters = [
            self._parse_route_status,
            self._parse_consolidation,
        ]
        
    def _parse_route_status(self, row, out):
        text = row[1].lower()
        mapping = {
            "with approved lptrp": "approved_lptrp",
            "no lptrp": "no_lptrp",
            "with approved mucep rrp/irip": "approved_mucep_rrp_irip",
            "no mucep rrp/irip": "no_mucep_rrp_irip",
            "new/developmental/missionary routes": "new_developmental_missionary_route",
        }
        for k, v in mapping.items():
            if k in text:
                out["route_status"] = v
                return

    def _parse_consolidation(self, row, out):
        text = row[1].lower()
        if "60%" in text:
            out["is_above_consolidation_threshold"] = "above" in text
        
    def parser(self, row: list) -> dict | None:
        
        # if any(f(row) for f in self.skip_filters):
        #     return None
        
        # out = {
        #     "route_name": row[0],
        #     "route_status": None,
        #     "is_above_consolidation_threshold": None,
        #     "region": self.region
        # }

        # for converter in self.converters:
        #     converter(row, out)
        
        # return out
        pass

class PUJParser:
    def __init__(self, region):
        self.region = region
        self.current_status = None
        self.current_consolidation = None

        self.headers = [
            "route_name",
            "route_status",
            "is_above_consolidation_threshold",
            "region"
        ]
        
        self.skip_filters = [
            lambda r: "franchising regulatory board" in r[0].lower(),
            lambda r: "puj routes" in r[0].lower(),
            lambda r: "count" in r[0].lower() and r[1] is not None and "route name" in r[1].lower()
        ]

        self.converters = [
            self._parse_route_status,
            self._parse_consolidation,
            self._parse_newline,
        ]
        
    def _parse_route_status(self, row) -> bool:
        text = (row[0] or "").lower()
        mapping = {
            "with approved lptrp": "approved_lptrp",
            "no lptrp": "no_lptrp",
            "with approved mucep rrp/irip": "approved_mucep_rrp_irip",
            "no mucep rrp/irip": "no_mucep_rrp_irip",
            "new/developmental/missionary routes": "new_developmental_missionary_route",
        }
        for k, v in mapping.items():
            if k in text:
                self.current_status = v
                self.current_consolidation = None
                # out["route_status"] = v
                return True

    def _parse_consolidation(self, row) -> bool:
        text = (row[0] or "").lower()
        if "60%" in text:
            self.current_consolidation = "above" in text
            return True
            # out["is_above_consolidation_threshold"] = "above" in text

    def _parse_newline(self, row):
        if row[1] and "\n" in row[1]:
            row[1] = row[1].replace("\n", " ")
        
    def parser(self, row: list) -> dict | None:
        
        if any(f(row) for f in self.skip_filters):
            return None
        # if row[1] == None: return None
            
        for converter in self.converters:
            is_header = converter(row)
            if is_header:
                return None
        return [ row[1], self.current_status, self.current_consolidation, self.region ]
        
class Parser:
    def __init__(self, region_name, transpo_type):
        self.region_name = region_name
        self.transpo_type = transpo_type
        
        self.cleaned_rows = []
        
        if transpo_type == "PUJ":
            self.parser_instance = PUJParser(region_name)
        else:
            self.parser_instance = UVParser(region_name)
        
        self.headers = self.parser_instance.headers

    def parse(self, rows):
        for row in rows:
            cleaned = self.parser_instance.parser(row)
            if cleaned:
                self.cleaned_rows.append(cleaned)
        return self.cleaned_rows

def get_shortname(name: str) -> str:
    region_map = {
        "caraga": "caraga",
        "central office": "main",
        "ilocos region": "ilocos",
        "cagayan valley": "cagayan_valley",
        "central luzon": "central_luzon",
        "calabarzon": "calabarzon",
        "mimaropa": "mimaropa",
        "bicol": "bicol",
        "western visayas": "western_visayas",
        "central visayas": "central_visayas",
        "eastern visayas": "eastern_visayas",
        "zamboanga": "zamboanga_peninsula",
        "mindanao": "northern_mindanao",
        "davao": "davao",
        "soccsksargen": "soccsksargen",
        "ncr routes": "ncr"
    }
    for k, v in region_map.values():
        if k in name.lower():
            return v

def get_table(filename):
    with pdfplumber.open(q) as pdf:
        all_rows = []
        for page in pdf.pages:
            table = page.extract_table()
            all_rows.extend(table)
    return all_rows

if __name__ == '__main__':
    # TODO: Get folders inside of the regions, map them, parse them(with name and all)
    # TODO: Get BARMM sources
    basedir = Path("./Regions")
    outputdir = Path("./output")
    outputdir.mkdir(exist_ok = True)
    
    for folder in basedir.iterdir():
        if not folder.is_dir(): continue
            
        shortname = get_shortname(folder)
        (outputdir / shortname).mkdir(exist_ok = True)
        for file in folder.iterdir():
            if not file.is_file(): continue
            
            if "without consolidated" in file.lower():
                continue
                # Skips unconsolidated routes
            
            manager = Parser(
                shortname,
                "PUJ" if "PUJ" in file else "UVX"
            )
            
            cleaned_data = manager.parse(
                basedir / folder / file
            )

            # TODO: Get save working
                

    # q = basedir / "Cordillera Routes" / "PUJ Routes with Consolidated Entities.pdf"
    # with pdfplumber.open(q) as pdf:
    #     all_rows = []
    #     for page in pdf.pages:
    #         table = page.extract_table()
    #         all_rows.extend(table)
    # manager = Parser("CAR", "PUJ")
    # cleaned_data = manager.parse(all_rows)
    # df = pd.DataFrame(cleaned_data, columns = manager.headers)
    # # print(df.head(20))
    # # print(df["is_above_consolidation_threshold"].unique())
    # # print(df.describe())
    # # print(df.dtypes)
    # # df["route_name"] = df["route_name"].str.replace("\n", " ", regex=False).str.strip()
    # print(df[df["route_name"].str.contains("\n", na=False)])


