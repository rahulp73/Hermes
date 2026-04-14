import csv
from pydantic import BaseModel, Field
from crewai.tools import BaseTool

class TimetableQuerySchema(BaseModel):
    pass

class QueryTimetableTool(BaseTool):
    name: str = "query_timetable_tool"
    description: str = (
        "Query Hermes's full weekly academic class timetable to check availability. "
        "Call this tool without any arguments to get the schedule for Monday through Friday."
    )
    args_schema: type[BaseModel] = TimetableQuerySchema

    def _run(self) -> str:
        try:
            with open("knowledge/timetable.csv", mode="r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                days = [d for d in reader.fieldnames if d != 'Time']
                
                # Build a dictionary to hold schedule for each day
                schedule_by_day = {day: [] for day in days}
                
                for row in reader:
                    time = row.get("Time")
                    for day in days:
                        class_name = row.get(day)
                        if time and class_name and class_name.strip():
                            schedule_by_day[day].append(f"{time}: {class_name.strip()}")
                
                output_lines = ["Full Academic Schedule:"]
                for day in days:
                    if schedule_by_day[day]:
                        output_lines.append(f"\n{day}:")
                        output_lines.extend(schedule_by_day[day])
                    else:
                        output_lines.append(f"\n{day}: No classes scheduled.")
                
                return "\n".join(output_lines)
                
        except FileNotFoundError:
            return "Error: timetable.csv not found in knowledge directory."
        except Exception as e:
            return f"Error reading timetable: {str(e)}"
